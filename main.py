import json
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse
import numpy as np
from pydantic import BaseModel
import xgboost as xgb

ml_bundle = {}

def load_lightweight_model():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(base_dir, 'model_data', 'meta.json'),
        os.path.join(base_dir, '..', 'model_data', 'meta.json'),
        os.path.join(base_dir, 'api', 'model_data', 'meta.json'),
        os.path.join(os.getcwd(), 'model_data', 'meta.json'),
        os.path.join(os.getcwd(), 'api', 'model_data', 'meta.json'),
    ]
    meta_path = None
    for c in candidates:
        if os.path.exists(c):
            meta_path = c
            break

    if not meta_path:
        raise FileNotFoundError(f"meta.json not found in candidates: {candidates}")

    model_dir = os.path.dirname(meta_path)
    with open(meta_path, 'r', encoding='utf-8') as f:
        meta = json.load(f)

    boosters = []
    calibrators = []
    for f_info in meta['folds']:
        booster = xgb.Booster()
        booster_file = os.path.join(model_dir, os.path.basename(f_info['booster']))
        booster.load_model(booster_file)
        boosters.append(booster)
        calibrators.append({
            'x': np.array(f_info['x_thresh']),
            'y': np.array(f_info['y_thresh'])
        })

    return {
        'boosters': boosters,
        'calibrators': calibrators,
        'threshold': float(meta.get('threshold', 0.3978))
    }

def predict_prob(model_bundle, d):
    row = [
        float(d['person_age']), float(d['person_income']), float(d['person_emp_length']),
        float(d['loan_amnt']), float(d['loan_int_rate']), float(d['loan_percent_income']),
        float(d['cb_person_cred_hist_length'])
    ]
    ho = str(d['person_home_ownership']).upper()
    for opt in ['MORTGAGE', 'OTHER', 'OWN', 'RENT']:
        row.append(1.0 if ho == opt else 0.0)
    li = str(d['loan_intent']).upper()
    for opt in ['DEBTCONSOLIDATION', 'EDUCATION', 'HOMEIMPROVEMENT', 'MEDICAL', 'PERSONAL', 'VENTURE']:
        row.append(1.0 if li == opt else 0.0)
    lg = str(d['loan_grade']).upper()
    for opt in ['A', 'B', 'C', 'D', 'E', 'F', 'G']:
        row.append(1.0 if lg == opt else 0.0)
    df_flag = str(d['cb_person_default_on_file']).upper()
    for opt in ['N', 'Y']:
        row.append(1.0 if df_flag == opt else 0.0)

    x_mat = xgb.DMatrix(np.array([row], dtype=np.float32))
    preds = [
        np.interp(b.predict(x_mat)[0], c['x'], c['y'])
        for b, c in zip(model_bundle['boosters'], model_bundle['calibrators'])
    ]
    return float(np.mean(preds))

@asynccontextmanager
async def lifespan(app: FastAPI):
    if not ml_bundle:
        ml_bundle.update(load_lightweight_model())
    yield
    ml_bundle.clear()

app = FastAPI(title="Credit Risk Assessment API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class LoanApplication(BaseModel):
    person_age: int
    person_income: float
    person_home_ownership: str
    person_emp_length: float
    loan_intent: str
    loan_grade: str
    loan_amnt: float
    loan_int_rate: float
    loan_percent_income: float
    cb_person_default_on_file: str
    cb_person_cred_hist_length: int

def generate_risk_reasons(data: LoanApplication, probability: float, threshold: float):
    reasons = []
    ratio = data.loan_percent_income
    max_safe_loan = round(data.person_income * 0.30)

    # 1. Debt-to-Income (DTI)
    if ratio > 0.30:
        reasons.append({
            "type": "negative",
            "factor": "Debt-to-Income",
            "detail": f"Loan represents {int(ratio*100)}% of annual income, surpassing the 30% safe borrowing cap (Max recommended: ${max_safe_loan:,.0f})."
        })
    elif ratio <= 0.15:
        reasons.append({
            "type": "positive",
            "factor": "Debt-to-Income",
            "detail": f"Conservative debt ratio ({int(ratio*100)}% of income) indicates minimal financial stress."
        })
    else:
        reasons.append({
            "type": "positive",
            "factor": "Debt-to-Income",
            "detail": f"Manageable loan burden ({int(ratio*100)}% of income) safely within the 30% threshold."
        })

    # 2. Credit Grade & Interest Rate
    if data.loan_grade.upper() in ["A", "B"]:
        reasons.append({
            "type": "positive",
            "factor": "Credit Grade",
            "detail": f"Prime borrower rating (Grade {data.loan_grade.upper()}) with favorable {data.loan_int_rate:.1f}% interest rate."
        })
    elif data.loan_grade.upper() in ["C", "D"]:
        reasons.append({
            "type": "neutral",
            "factor": "Credit Grade",
            "detail": f"Moderate credit tier (Grade {data.loan_grade.upper()}) at {data.loan_int_rate:.1f}% interest rate."
        })
    else:
        reasons.append({
            "type": "negative",
            "factor": "Credit Grade",
            "detail": f"Subprime risk grade (Grade {data.loan_grade.upper()}) with elevated {data.loan_int_rate:.1f}% interest rate."
        })

    # 3. Prior Default History
    if data.cb_person_default_on_file.upper() == "Y":
        reasons.append({
            "type": "negative",
            "factor": "Default History",
            "detail": "Historical default on credit record significantly increases risk classification."
        })
    else:
        reasons.append({
            "type": "positive",
            "factor": "Default History",
            "detail": f"Clean credit file with 0 defaults over {data.cb_person_cred_hist_length} years of credit history."
        })

    # 4. Home Ownership & Asset Collateral
    if data.person_home_ownership.upper() in ["MORTGAGE", "OWN"]:
        reasons.append({
            "type": "positive",
            "factor": "Home Ownership",
            "detail": f"Homeowner status ({data.person_home_ownership.title()}) provides residential stability and financial collateral."
        })
    elif data.person_home_ownership.upper() == "RENT":
        if ratio > 0.30:
            reasons.append({
                "type": "negative",
                "factor": "Home Ownership",
                "detail": "Renting without home equity leaves no collateral buffer to back high debt."
            })
        else:
            reasons.append({
                "type": "neutral",
                "factor": "Home Ownership",
                "detail": "Renter status without property collateral."
            })

    # 5. Employment History
    if data.person_emp_length >= 5:
        reasons.append({
            "type": "positive",
            "factor": "Employment",
            "detail": f"Long-standing employment tenure ({data.person_emp_length:.1f} years) confirms income stability."
        })
    elif data.person_emp_length < 1.5:
        reasons.append({
            "type": "neutral",
            "factor": "Employment",
            "detail": f"Short job history ({data.person_emp_length:.1f} years) indicates potential income variability."
        })

    # Actionable Recommendation
    if probability >= threshold:
        if ratio > 0.30:
            recommendation = f"To lower default risk into the approval range, reduce the requested loan to ${max_safe_loan:,.0f} (30% of income) or apply with a co-borrower."
        elif data.cb_person_default_on_file.upper() == "Y":
            recommendation = "Due to past credit default, reducing the loan amount and choosing a shorter repayment schedule will improve approval likelihood."
        else:
            recommendation = "Consider requesting a lower loan amount or extending your tenure to qualify under standard risk limits."
    else:
        recommendation = "Application meets standard underwriting criteria with safe debt-to-income and acceptable risk metrics."

    return reasons, recommendation

def ensure_model_loaded():
    if not ml_bundle:
        ml_bundle.update(load_lightweight_model())

@app.get("/")
@app.get("/api")
@app.get("/api/")
@app.get("/api/index")
@app.get("/api/index.py")
@app.get("/health")
@app.get("/api/health")
def get_index():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    for candidate in [
        os.path.join(base_dir, "public", "index.html"),
        os.path.join(base_dir, "index.html"),
        os.path.join(base_dir, "static", "index.html")
    ]:
        if os.path.exists(candidate):
            return FileResponse(candidate)
    return HTMLResponse("<h1>Credit Risk Assessment API is running</h1>", status_code=200)

@app.post('/')
@app.post('/predict')
@app.post('/predict/')
@app.post('/api')
@app.post('/api/')
@app.post('/api/predict')
@app.post('/api/predict/')
@app.post('/api/index')
@app.post('/api/index.py')
@app.post('/{full_path:path}')
def predict(data: LoanApplication):
    ensure_model_loaded()
    payload = data.model_dump() if hasattr(data, 'model_dump') else data.dict()
    probability = predict_prob(ml_bundle, payload)
    threshold = float(ml_bundle.get('threshold', 0.3978))
    prediction = int(probability >= threshold)

    reasons, recommendation = generate_risk_reasons(data, probability, threshold)

    return {
        "default_probability": probability,
        "default_prediction": float(prediction),
        "threshold": threshold,
        "Result": "High Risk" if prediction == 1 else "Low Risk",
        "reasons": reasons,
        "recommendation": recommendation,
        "max_recommended_loan": round(data.person_income * 0.30)
    }

# Also mount static files if present
base_dir = os.path.dirname(os.path.abspath(__file__))
static_dir = os.path.join(base_dir, "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir, html=True), name="static")

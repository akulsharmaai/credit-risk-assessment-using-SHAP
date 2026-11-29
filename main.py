from fastapi import FastAPI
from pydantic import BaseModel
import pandas as pd
import joblib
from contextlib import asynccontextmanager
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

ml_model = {}

@asynccontextmanager
async def lifespan(app: FastAPI):
    ml_model['model'] = joblib.load('credit_risk_model.pkl')
    ml_model['threshold'] = float(joblib.load('best_threshold.pkl'))
    print(f"Loaded model: {type(ml_model['model']).__name__}, threshold: {ml_model['threshold']:.4f}")
    yield
    ml_model.clear()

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

@app.post('/predict')
def predict(data: LoanApplication):
    payload = data.model_dump() if hasattr(data, 'model_dump') else data.dict()
    input_df = pd.DataFrame([payload])

    probability = float(ml_model['model'].predict_proba(input_df)[:, 1][0])
    threshold = float(ml_model.get('threshold', 0.3978))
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

app.mount("/", StaticFiles(directory="static", html=True), name="static")

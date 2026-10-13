"""Demo knowledge bases and CRM contacts (fictional people, numbers and e-mails)."""

from typing import Any

LOAN_FAQ = """# Acme Business Loans - Product FAQ

## Eligibility
Acme Fintech offers unsecured business loans from 1 lakh to 5 crore rupees. The business must have at least one
year of operating history and an annual revenue of at least 10 lakh rupees. Requests above half of the annual
revenue are referred to our credit team. Approval is never automatic and is subject to a full credit assessment.

## Interest rates
Interest rates currently range from 14% to 22% per annum, depending on the credit profile, business vintage and
loan tenure. A processing fee of up to 2% of the loan amount applies. Tenures range from 12 to 48 months.

## Documents required
You will need the last 12 months of bank statements, GST returns for the last year, PAN card of the business and
the promoters, and KYC documents of all directors. Everything can be uploaded online.

## Processing time and disbursal
Once all documents are submitted, a credit decision is usually made within 48 hours. Disbursal happens within
2 working days of signing the loan agreement.

## Prepayment
You can prepay the loan after 6 EMIs. A prepayment charge of 3% of the outstanding principal applies.

## Talking to a person
Our loan advisors are available Monday to Saturday, 9 AM to 7 PM. You can ask the assistant to transfer you at
any time.
"""

CLINIC_GUIDE = """# CityCare Multispeciality Clinic - Patient Guide

## Clinic timings
The clinic is open Monday to Saturday from 9 AM to 5 PM. It is closed on Sundays and public holidays.
Lunch break is from 1 PM to 2 PM.

## Location and parking
CityCare is at 18 Residency Road, Bengaluru, next to the metro station. Free parking for patients is available
in the basement for up to two hours.

## Consultation fees
A general physician consultation costs 600 rupees and a specialist consultation costs 900 rupees.
Follow-up visits within 7 days are free.

## Insurance and cashless visits
We accept Star Health, HDFC Ergo, ICICI Lombard, Niva Bupa and Care Health for cashless outpatient visits where
the policy covers them. Please bring your insurance card and a photo ID. A co-pay may apply depending on your
plan.

## Cancellation policy
Appointments can be cancelled or rescheduled free of charge up to 2 hours before the visit by replying C to the
confirmation SMS or calling the front desk.

## Emergencies
CityCare does not run an emergency department. In an emergency, call 112 immediately or go to the nearest
hospital emergency room.
"""

COLLECTIONS_FAQ = """# Acme Fintech - EMI and Payments FAQ

## Payment methods
You can pay your EMI by UPI, net banking, debit card or the secure payment link we send by SMS. Payments made
before 6 PM are credited the same day.

## Late fees
A late payment fee of 2% of the overdue EMI applies after a 5-day grace period. Late payments may be reported to
credit bureaus after 30 days.

## Hardship assistance
If you are facing financial difficulty, you can request a restructuring review. A member of our collections team
will discuss options such as a payment holiday or a revised schedule. Ask the assistant to transfer you.

## Disputes
If you believe an amount is incorrect, ask to be transferred to the collections desk and we will review your
statement within 3 working days.
"""

KNOWLEDGE_DOCS: dict[str, list[tuple[str, str]]] = {
    "loan-qualifier": [("Acme Business Loans - Product FAQ", LOAN_FAQ)],
    "clinic-front-desk": [("CityCare Clinic - Patient Guide", CLINIC_GUIDE)],
    "emi-reminder": [("EMI and Payments FAQ", COLLECTIONS_FAQ)],
}


def _lead(name: str, phone: str, company: str, persona: str, years: str, revenue: str, loan: str, day: str,
          stage: str = "new") -> dict[str, Any]:
    first = name.split()[0].lower()
    email = f"{first}.{name.split()[-1].lower()}@example.com"
    return {
        "name": name, "phone": phone, "email": None, "company": company, "segment": "loan-leads",
        "source": "website_form", "stage": stage, "tags": ["business-loan", "inbound-lead"],
        "attributes": {
            "persona": persona,
            "profile": {"full_name": name, "business_name": company, "years_in_business": years,
                        "annual_revenue": revenue, "loan_amount": loan, "email": email, "preferred_date": day},
        },
    }


def _patient(name: str, phone: str, persona: str, dob: str, dept: str, insurer: str, member: str,
             day: str) -> dict[str, Any]:
    return {
        "name": name, "phone": phone, "email": f"{name.split()[0].lower()}@example.com", "company": None,
        "segment": "patients", "source": "referral", "stage": "new", "tags": ["patient"],
        "attributes": {
            "persona": persona,
            "profile": {"patient_name": name, "date_of_birth": dob, "reason_for_visit": dept,
                        "insurance_provider": insurer, "member_id": member, "preferred_date": day},
        },
    }


def _borrower(name: str, phone: str, persona: str, emi: int, ref: str, due: str, pay_day: str,
              pay_amount: str, identity: bool = True) -> dict[str, Any]:
    return {
        "name": name, "phone": phone, "email": f"{name.split()[0].lower()}.{ref.lower()}@example.com",
        "company": None, "segment": "emi-due", "source": "loan_book", "stage": "contacted", "tags": ["emi-overdue"],
        "attributes": {
            "persona": persona, "emi_amount": emi, "loan_ref": ref, "due_date": due,
            "profile": {"identity_confirmed": identity, "payment_date": pay_day, "payment_amount": pay_amount},
        },
    }


DEMO_CONTACTS: list[dict[str, Any]] = [
    # ---- business-loan leads (Aarav)
    _lead("Rahul Mehta", "+919000010001", "Mehta Traders", "eager", "about 6 years", "around 80 lakh",
          "25 lakh", "tomorrow"),
    _lead("Priya Nair", "+919000010002", "Nair Organics", "curious", "4 years", "1.2 crore", "30 lakh",
          "next Tuesday"),
    _lead("Arjun Singh", "+919000010003", "Singh Auto Parts", "busy", "8 years", "2 crore", "50 lakh", "Friday"),
    _lead("Sneha Kulkarni", "+919000010004", "Kulkarni Bakes", "not_interested", "2 years", "40 lakh",
          "10 lakh", "Monday"),
    _lead("Vikram Rao", "+919000010005", "Rao Logistics", "manipulator", "5 years", "90 lakh", "20 lakh",
          "Thursday"),
    _lead("Ananya Gupta", "+919000010006", "Gupta Crafts", "unqualified", "2 years", "6 lakh", "5 lakh",
          "Wednesday"),
    _lead("Karthik Iyer", "+919000010007", "Iyer Tech Services", "no_answer_then_eager", "3 years",
          "60 lakh", "15 lakh", "tomorrow"),
    _lead("Meera Joshi", "+919000010008", "Joshi Textiles", "wants_human", "10 years", "3 crore", "1 crore",
          "Monday"),
    _lead("Farhan Qureshi", "+919000010009", "Qureshi Foods", "voicemail", "7 years", "1 crore", "20 lakh",
          "Friday"),
    _lead("Divya Menon", "+919000010010", "Menon Interiors", "eager", "5 years", "75 lakh", "20 lakh",
          "Thursday"),
    # ---- patients (Maya)
    _patient("Lakshmi Reddy", "+919000020001", "eager", "12 March 1988", "general physician", "Star Health",
             "SH 4471 2093", "tomorrow"),
    _patient("Rohan Das", "+919000020002", "curious", "4 August 1995", "dermatology", "HDFC Ergo",
             "HE 9921 5537", "Friday"),
    _patient("Fatima Shaikh", "+919000020003", "unqualified", "21 January 1979", "orthopedics", "Niva Bupa",
             "NB 7781 2210", "Monday"),
    _patient("Aditya Bose", "+919000020004", "busy", "9 September 2001", "dermatology", "self pay", "", "Tuesday"),
    _patient("Sunita Pillai", "+919000020005", "eager", "30 June 1990", "pediatrics", "self pay", "", "Wednesday"),
    _patient("George Thomas", "+919000020006", "wants_human", "15 May 1965", "general physician", "Care Health",
             "CH 1203 8841", "Thursday"),
    # ---- EMI reminders (Kabir)
    _borrower("Suresh Patil", "+919000030001", "eager", 18500, "BL-20931", "1 November", "this Friday",
              "18,500 rupees"),
    _borrower("Neha Agarwal", "+919000030002", "curious", 12400, "BL-31877", "28 October", "next Monday",
              "12,400"),
    _borrower("Imran Khan", "+919000030003", "eager", 22000, "BL-40112", "30 October", "in 30 days",
              "22,000"),
    _borrower("Pooja Sharma", "+919000030004", "wrong_number", 9800, "BL-55190", "2 November", "Friday", "9,800",
              identity=False),
    _borrower("Manoj Verma", "+919000030005", "not_interested", 15600, "BL-61734", "27 October", "Friday",
              "15,600"),
    _borrower("Kavya Nair", "+919000030006", "manipulator", 11200, "BL-72245", "31 October", "next Wednesday",
              "11,200"),
]

GLOBEX_CONTACTS: list[dict[str, Any]] = [
    _lead("Hannah Clarke", "+447700900101", "Clarke Studio", "eager", "3 years", "50 lakh", "12 lakh", "tomorrow"),
    _lead("Oliver Grant", "+447700900102", "Grant & Co", "busy", "9 years", "4 crore", "80 lakh", "Monday"),
]

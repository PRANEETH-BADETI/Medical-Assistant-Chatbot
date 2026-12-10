"""Durable, shared maximum-cost reservation before paid Gemini generation.

USD micro-units, conservative 10% cushion, no automatic refund or reset.
Only reviewed text/image generation rates are permitted. No built-in paid tools.
"""
import math
import os
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from .models import AIBudget
from .database import create_database_engine
from .answering import ModelUnavailable, AIBudgetExceeded

# USD per million tokens; Flash uses the higher announced January 2027 rates
# even during the December discount. Reservations include maximum thinking/output.
REVIEWED_RATES = {
    'gemini-embedding-001': (.15, 0),
    'gemini-3.1-flash-lite': (.25, 1.5),
    'gemini-3.5-flash-lite': (.30, 2.5),
    'gemini-3.6-flash': (1.5, 7.5),
}

def reservation_cost(model,input_tokens,output_tokens):
    if model not in REVIEWED_RATES: raise ModelUnavailable('Unbudgeted model')
    if any(type(n) is not int or n<0 for n in (input_tokens,output_tokens)):
        raise ModelUnavailable('Invalid budget token counts')
    input_rate,output_rate=REVIEWED_RATES[model]
    return math.ceil((input_tokens*input_rate+output_tokens*output_rate)*1.1)

def cap_enabled():
    return os.getenv('AI_SPENDING_CAP_ENABLED', '1') != '0'


def reserve(model,input_tokens,output_tokens):
    if not cap_enabled():
        return
    if not os.getenv('AI_TEST_BUDGET_USD'):
        raise ModelUnavailable('Configure an authorized AI spending limit before paid requests')
    cost=reservation_cost(model,input_tokens,output_tokens)
    limit=int(float(os.environ['AI_TEST_BUDGET_USD'])*1_000_000)
    maximum_calls=int(os.getenv('AI_TEST_MAX_CALLS','96'))
    if not 1<=maximum_calls<=10000 or limit<=0: raise ModelUnavailable('Invalid AI budget limits')
    engine=create_database_engine(os.environ['DATABASE_URL'],hide_parameters=True)
    key=os.getenv('AI_TEST_BUDGET_ID','approved-synthetic-v3')
    try:
        with Session(engine) as db:
            db.execute(insert(AIBudget).values(id=key,limit_micro=limit,reserved_micro=0,calls=0).on_conflict_do_nothing())
            updated=db.execute(update(AIBudget).where(AIBudget.id==key,
                AIBudget.reserved_micro+cost<=AIBudget.limit_micro,AIBudget.calls<maximum_calls)
                .values(reserved_micro=AIBudget.reserved_micro+cost,calls=AIBudget.calls+1).returning(AIBudget.id)).scalar()
            db.commit()
            if updated is None: raise AIBudgetExceeded('Authorized test budget exhausted')
    finally: engine.dispose()

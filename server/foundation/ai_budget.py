"""Durable, shared maximum-cost reservation before paid Gemini generation.

USD micro-units, conservative 10% cushion, no automatic refund or reset.
Only the reviewed model/rates are permitted while this staging budget is enabled.
"""
import math
import os
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from .models import AIBudget
from .database import create_database_engine
from .answering import ModelUnavailable

def reserve(model,input_tokens,output_tokens):
    if not os.getenv('AI_TEST_BUDGET_USD'): return
    if model!='gemini-3.1-flash-lite': raise ModelUnavailable('Unbudgeted model')
    limit=int(float(os.environ['AI_TEST_BUDGET_USD'])*1_000_000)
    cost=math.ceil((input_tokens*.25+output_tokens*1.5)*1.1)
    engine=create_database_engine(os.environ['DATABASE_URL'],hide_parameters=True)
    key=os.getenv('AI_TEST_BUDGET_ID','approved-synthetic-v3')
    try:
        with Session(engine) as db:
            db.execute(insert(AIBudget).values(id=key,limit_micro=limit,reserved_micro=0,calls=0).on_conflict_do_nothing())
            updated=db.execute(update(AIBudget).where(AIBudget.id==key,
                AIBudget.reserved_micro+cost<=AIBudget.limit_micro,AIBudget.calls<96)
                .values(reserved_micro=AIBudget.reserved_micro+cost,calls=AIBudget.calls+1).returning(AIBudget.id)).scalar()
            db.commit()
            if updated is None: raise ModelUnavailable('Authorized test budget exhausted')
    finally: engine.dispose()

"""Authored short reference summaries; no third-party article reproduction."""
from uuid import uuid5, NAMESPACE_URL
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert
from .assistant_models import KnowledgePassage
from .database import create_database_engine
from .embeddings import vector_literal
import os

SOURCES = [
 ("PET scan and cancer", "MedlinePlus (NLM)", "https://medlineplus.gov/lab-tests/pet-scan/",
  "PET means positron emission tomography. A PET scan uses a radioactive tracer to show tissue and organ activity. It is used to investigate cancer and other conditions and may be combined with CT. Increased activity needs medical interpretation; a scan is part of a clinical evaluation."),
 ("Low platelets and bleeding", "NHLBI, NIH", "https://www.nhlbi.nih.gov/health/platelet-disorders/symptoms",
  "Platelets help blood clot. Low platelets may be associated with easy bruising, tiny skin bleeding spots, nosebleeds or gum bleeding. Some people have no symptoms. A falling count needs clinician assessment of the result and its cause. Significant bleeding requires urgent medical attention."),
 ("Malaria testing", "CDC", "https://www.cdc.gov/malaria/testing/",
  "Malaria is confirmed with blood testing for infection. Symptoms and exposure history guide assessment. Blood smear microscopy and rapid diagnostic tests are used; a blood smear confirms rapid test results. A low platelet count alone does not confirm malaria. A clinician must assess symptoms and arrange appropriate testing."),
]

def main():
    with Session(create_database_engine(os.environ['DATABASE_URL'],hide_parameters=True)) as db:
        for title,publisher,url,text in SOURCES:
            db.execute(insert(KnowledgePassage).values(id=uuid5(NAMESPACE_URL,url+'#vitaai-summary-v1'),
                slug='reference-'+uuid5(NAMESPACE_URL,url).hex,title=title,publisher=publisher,url=url,
                version='2026-12-06',license='Original VitaAI paraphrase; linked authoritative source',
                active=True,text=text,embedding=vector_literal(text)).on_conflict_do_nothing())
        db.commit()
    print('Three authored reference summaries indexed')

if __name__ == '__main__': main()

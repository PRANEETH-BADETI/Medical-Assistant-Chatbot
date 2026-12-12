"""Source-preserving measurement normalization. See THIRD_PARTY_NOTICES.md.

Conversions are explicit and analyte-scoped; unknowns never gain guessed units.
The catalog is deliberately data-driven and can grow through reviewed aliases.
"""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

CATALOG = {
    'Hemoglobin': ['hemoglobin', 'haemoglobin', 'hb', 'hemoglobin hb'],
    'Platelets': ['platelets', 'platelet count', 'plt', 'total platelet count'],
    'White blood cells': ['wbc', 'wbc count', 'white blood cells', 'total wbc count', 'leukocyte count'],
    'Red blood cells': ['rbc', 'total rbc count', 'red blood cells'],
    'CRP': ['crp', 'c reactive protein', 'c reactive protein crp'],
    'HbA1c': ['hba1c', 'hemoglobin a1c', 'glycated hemoglobin', 'glycosylated haemoglobin'],
    'Fasting glucose': ['fasting glucose', 'fasting blood glucose', 'fasting blood sugar', 'fbs'],
    'Glucose': ['glucose', 'blood glucose', 'random blood glucose', 'rbs'],
    'Creatinine': ['creatinine', 'serum creatinine'],
    'Total cholesterol': ['total cholesterol', 'cholesterol total'],
    'LDL cholesterol': ['ldl', 'ldl cholesterol', 'cholesterol ldl calculated'],
    'HDL cholesterol': ['hdl', 'hdl cholesterol', 'cholesterol hdl'],
    'Triglycerides': ['triglycerides', 'triglyceride'],
    'TSH': ['tsh', 'thyroid stimulating hormone'],
    'Vitamin D': ['vitamin d', '25 oh vitamin d', '25 hydroxy vitamin d'],
    'Hematocrit': ['hematocrit', 'haematocrit', 'pcv', 'packed cell volume pcv'],
    'MCV': ['mcv', 'mean corpuscular volume mcv', 'mean corpuscular volume'],
    'ALT': ['alt', 'alanine aminotransferase', 'alanine aminotransferase alt', 'sgpt'],
    'AST': ['ast', 'aspartate aminotransferase', 'sgot'],
}

def name_key(text):
    return re.sub(r'[^a-z0-9]+', ' ', text.casefold()).strip()

ALIASES = {name_key(alias): name for name, aliases in CATALOG.items() for alias in aliases}

def normalize_unit(unit):
    key = (unit or '').strip().replace('µ','u').replace('μ','u').replace('³','3').replace('⁹','9')
    key = re.sub(r'[\s*^()]', '', key).casefold().replace('×','x')
    aliases = {'g/dl':'g/dL', 'g/l':'g/L', 'mg/dl':'mg/dL', 'mg/l':'mg/L',
               'mmol/l':'mmol/L', '%':'%', 'percent':'%', 'fl':'fL',
               '10x9/l':'10^9/L', '109/l':'10^9/L', 'x109/l':'10^9/L',
               '103/ul':'10^9/L', 'x103/ul':'10^9/L', 'k/ul':'10^9/L',
               '/ul':'/uL', 'cells/ul':'/uL', '/mm3':'/uL', 'cumm':'/uL',
               'iu/l':'IU/L', 'u/l':'U/L', 'ng/ml':'ng/mL', 'pg':'pg'}
    return aliases.get(key, (unit or '').strip())

def normalize(values):
    """Return raw + canonical representations, never modifying the input."""
    raw = str(values.get('value','')).strip()
    name = ALIASES.get(name_key(values.get('name','')), values.get('name','').strip())
    unit = normalize_unit(values.get('unit'))
    result = {'name': name, 'unit': unit, 'raw': dict(values), 'numeric': None,
              'context': values.get('context') or 'unspecified',
              'specimen': values.get('specimen') or 'unspecified'}
    if values.get('comparator') or not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', raw):
        return result
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return result
    if name in ('Platelets','White blood cells') and unit == '/uL':
        number, unit = number / Decimal(1000), '10^9/L'
    elif name in ('Glucose','Fasting glucose') and unit == 'mmol/L':
        number, unit = number * Decimal('18.0182'), 'mg/dL'
    elif name == 'Hemoglobin' and unit == 'g/L':
        number, unit = number / Decimal(10), 'g/dL'
    elif name == 'CRP' and unit == 'mg/dL':
        number, unit = number * Decimal(10), 'mg/L'
    result.update(unit=unit, numeric=float(number), canonical_value=format(number.normalize(),'f'))
    return result

def report_day(raw):
    value = (raw or '').strip()
    numeric=re.fullmatch(r'(\d{1,2})[/-](\d{1,2})[/-](\d{4})',value)
    if numeric and int(numeric[1])<=12 and int(numeric[2])<=12:
        return None  # ambiguous day/month order requires source clarification
    for form in ('%Y-%m-%d','%d/%m/%Y','%d-%m-%Y','%d %b %Y','%B %d, %Y'):
        try:
            return datetime.strptime(value[:10] if form == '%Y-%m-%d' else value, form).date().isoformat()
        except ValueError:
            pass
    return None

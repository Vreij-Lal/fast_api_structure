from pydantic import BaseModel


from pydantic import BaseModel


class CSVImportSummary(BaseModel):
    inserted: int
    skipped: int
    questionnaires: int = 0
    errors: int = 0

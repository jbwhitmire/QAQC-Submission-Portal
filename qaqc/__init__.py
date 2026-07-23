"""QAQC Form Validator — validate PowerDB / NETA electrical test PDFs.

Pipeline: identify test page -> extract fields -> validate (format + range)
-> aggregate to Excel/HTML.  Test-page definitions live as YAML in definitions/.
"""

__version__ = "0.1.0"

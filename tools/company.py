"""Company Info tool - tra DB nội bộ."""

from registry.models import ToolDefinition
from services.company_db import query_company

query_company_tool = ToolDefinition(
    name="query_company",
    description=(
        "Look up a company in the internal CRM database by email domain (e.g. 'samsung.com') or company name. "
        "Returns status ('customer' = existing client, 'prospect' = contacted before), contacts and past interactions. "
        "Returns found=false if the company is not in the database."
    ),
    input_schema={
        "type": "object",
        "properties": {"domain_or_name": {"type": "string", "description": "Email domain or company name."}},
        "required": ["domain_or_name"],
    },
    required_scopes=["company:read"],
    handler=query_company,
)

ALL_COMPANY_TOOLS = [query_company_tool]

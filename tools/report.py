"""Report tool - xuất briefing ra file."""

from registry.models import ToolDefinition
from services.report_export import export_report

export_report_tool = ToolDefinition(
    name="export_report",
    description=(
        "Export a briefing written in Markdown to files (md, docx, pdf) under reports/<name>/. "
        "Returns the file paths. Vietnamese diacritics are supported."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "markdown": {"type": "string", "description": "Full briefing in Markdown."},
            "name": {"type": "string", "description": "Folder name, e.g. the run id or company slug (letters, digits, _ and - only)."},
            "formats": {
                "type": "array",
                "items": {"type": "string", "enum": ["md", "docx", "pdf"]},
                "description": "Formats to export (default: all three).",
            },
        },
        "required": ["markdown", "name"],
    },
    required_scopes=["report:write"],
    handler=export_report,
)

ALL_REPORT_TOOLS = [export_report_tool]

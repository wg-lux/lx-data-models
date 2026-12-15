from lx_dtypes.models.contracts.report_rules import ValidationScalar

type ValidationScalarList = list[ValidationScalar]
type ValidationValue = ValidationScalar | ValidationScalarList
type ValidationParams = dict[str, ValidationValue]
type ValidationIssueScalar = ValidationScalar | None
# One numeric list keeps each item's int or float type (a separate list[float]
# branch would coerce ints) and maps to a single number[] in generated clients.
type ValidationIssueValue = (
    ValidationIssueScalar | list[str] | list[int | float] | list[bool]
)
type ValidationIssueDetails = dict[str, ValidationIssueValue]

class BillingError(Exception):
    """Base exception for draft billing operations."""


class BillingValidationError(BillingError):
    pass


class BillingConfigurationError(BillingError):
    pass


class BillNotFoundError(BillingError):
    pass


class BillStateError(BillingError):
    pass


class StaleBillVersionError(BillingError):
    pass


class IdempotencyConflictError(BillingError):
    pass


class BillLineNotFoundError(BillingError):
    pass


class BillAccessError(BillingError):
    pass


class ProductUnavailableError(BillingError):
    pass


class DiscountApprovalRequiredError(BillingError):
    pass


class DiscountValidationError(BillingError):
    pass



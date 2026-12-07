class CatalogError(Exception):
    """Base class for catalog service failures."""


class CatalogValidationError(CatalogError, ValueError):
    """Raised when catalog input violates a business rule."""


class CategoryNotFoundError(CatalogError, LookupError):
    """Raised when the requested category does not exist."""


class DuplicateCategoryNameError(CatalogValidationError):
    """Raised when a category name is already in use."""


class InactiveCategoryError(CatalogValidationError):
    """Raised when a product is assigned to an inactive category."""


class ProductNotFoundError(CatalogError, LookupError):
    """Raised when the requested product does not exist."""


class DuplicateProductCodeError(CatalogValidationError):
    """Raised if a generated product code is already present."""

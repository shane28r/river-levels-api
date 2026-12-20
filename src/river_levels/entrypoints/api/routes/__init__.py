"""HTTP route modules, one router per resource."""

# Read routes answer HEAD like GET without the body (RFC 9110 requires it alongside GET).
# The OpenAPI document only lists GET (see ``problems._document_problems``).
READ_METHODS = ["GET", "HEAD"]

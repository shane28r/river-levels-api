"""Domain exceptions.

Every exception the domain raises inherits from `DomainError`, so the API layer can map
each one to a response in a single place.
"""


class DomainError(Exception):
    """Base class for every domain exception."""


class InvalidDomainValueError(DomainError, ValueError):
    """A value broke one of the domain's rules when an object was built or used."""


class StationNotFoundError(DomainError):
    """No station has the given reference."""

    def __init__(self, reference: str) -> None:
        self.reference = reference
        super().__init__(f"No station with reference {reference!r}")

    def __reduce__(self) -> tuple[type["StationNotFoundError"], tuple[str]]:
        # Rebuild from the reference, not the message, so the error survives pickling.
        return (type(self), (self.reference,))


class MeasureNotFoundError(DomainError):
    """A station has no measure with the given id."""

    def __init__(self, station_reference: str, measure_id: str) -> None:
        self.station_reference = station_reference
        self.measure_id = measure_id
        super().__init__(f"Station {station_reference!r} has no measure {measure_id!r}")

    def __reduce__(self) -> tuple[type["MeasureNotFoundError"], tuple[str, str]]:
        # Rebuild from the identifiers, not the message, so the error survives pickling.
        return (type(self), (self.station_reference, self.measure_id))

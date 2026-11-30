from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative registry only. The application must not call ``metadata.create_all``."""

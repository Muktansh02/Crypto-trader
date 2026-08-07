"""Repository layer — hides SQLAlchemy behind domain-oriented interfaces.

Per ARCHITECTURE.md, services depend on repositories, never on SQLAlchemy
sessions/models directly. `BaseRepository` provides the generic CRUD shape;
concrete repositories (added alongside their tables in later phases) extend
it with entity-specific queries.
"""

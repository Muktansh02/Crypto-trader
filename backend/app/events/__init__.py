"""Lightweight in-process event architecture (task spec §"Event System").

Deliberately not Kafka/Redis Streams/etc — an in-memory pub/sub bus is
sufficient at this phase's scale (ARCHITECTURE.md §20 already earmarks a
future message-bus upgrade path without redesigning producers/consumers).
"""

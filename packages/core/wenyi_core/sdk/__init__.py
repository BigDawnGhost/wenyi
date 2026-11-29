"""Programmer-facing Core APIs: import only the domain your workflow uses.

Text steps live in ``wenyi_core.sdk.steps``. Documents, editions, model tasks,
language packs, prompt customization, evidence review and checkpointed books
have separate modules here; importing this namespace never opens a project.
"""

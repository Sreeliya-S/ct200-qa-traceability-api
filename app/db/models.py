from __future__ import annotations

from sqlalchemy import Column, Integer, String, Text, ForeignKey, DateTime, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.database import Base


class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    version_label = Column(String(50), nullable=False)
    file_name = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    nodes = relationship("DocumentNode", back_populates="version")
    selections = relationship("Selection", back_populates="version")


class DocumentNode(Base):
    __tablename__ = "document_nodes"

    id = Column(Integer, primary_key=True, index=True)
    version_id = Column(Integer, ForeignKey("document_versions.id"), nullable=False)
    node_key = Column(String(255), nullable=False, index=True)
    heading = Column(String(500), nullable=False)
    level = Column(Integer, nullable=False)
    body_text = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=False)
    parent_id = Column(Integer, ForeignKey("document_nodes.id"), nullable=True)
    path = Column(String(1000), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    version = relationship("DocumentVersion", back_populates="nodes")
    parent = relationship("DocumentNode", remote_side=[id], back_populates="children")
    children = relationship("DocumentNode", back_populates="parent")


class Selection(Base):
    __tablename__ = "selections"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    version_id = Column(Integer, ForeignKey("document_versions.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    version = relationship("DocumentVersion", back_populates="selections")
    items = relationship("SelectionItem", back_populates="selection")
    generations = relationship("GeneratedTestCaseSet", back_populates="selection")


class SelectionItem(Base):
    __tablename__ = "selection_items"

    id = Column(Integer, primary_key=True, index=True)
    selection_id = Column(Integer, ForeignKey("selections.id"), nullable=False)
    node_id = Column(Integer, ForeignKey("document_nodes.id"), nullable=False)
    node_version_id = Column(Integer, ForeignKey("document_versions.id"), nullable=False)
    content_hash = Column(String(64), nullable=False)

    selection = relationship("Selection", back_populates="items")


class GeneratedTestCaseSet(Base):
    __tablename__ = "generated_test_case_sets"

    id = Column(Integer, primary_key=True, index=True)
    selection_id = Column(Integer, ForeignKey("selections.id"), nullable=False)
    source_version_id = Column(Integer, ForeignKey("document_versions.id"), nullable=False)
    prompt_hash = Column(String(64), nullable=False)
    payload = Column(JSON, nullable=False)
    status = Column(String(20), nullable=False, default="VALID")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    selection = relationship("Selection", back_populates="generations")

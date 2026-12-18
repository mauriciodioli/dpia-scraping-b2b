"""Existing language catalogue and publication links."""
from utils.db import db


class Idioma(db.Model):
    __tablename__ = 'idiomas'
    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(10), nullable=False, unique=True)
    nombre = db.Column(db.String(100), nullable=False)
    created_at = db.Column(db.DateTime)

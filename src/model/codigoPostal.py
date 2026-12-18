from flask import Blueprint
from utils.db import db, ma
from sqlalchemy import inspect


codigoPostal = Blueprint('codigoPostal', __name__)

from model.idioma import Idioma


class GeoPais(db.Model):
    __tablename__ = 'geo_pais'
    id = db.Column(db.Integer, primary_key=True)
    iso2 = db.Column(db.String(2), nullable=False, unique=True)
    nombre = db.Column(db.String(150), nullable=False)
    idioma_id = db.Column(db.Integer, db.ForeignKey(Idioma.id))


class GeoCiudad(db.Model):
    __tablename__ = 'geo_ciudad'
    __table_args__ = (db.UniqueConstraint('id', 'pais_id'),)
    id = db.Column(db.Integer, primary_key=True)
    pais_id = db.Column(db.Integer, db.ForeignKey('geo_pais.id'), nullable=False)
    nombre = db.Column(db.String(150), nullable=False)
    region = db.Column(db.String(150), nullable=False, default='')


class GeoCiudadCodigoPostal(db.Model):
    __tablename__ = 'geo_ciudad_codigo_postal'
    __table_args__ = (
        db.ForeignKeyConstraint(['ciudad_id', 'pais_id'], ['geo_ciudad.id', 'geo_ciudad.pais_id']),
        db.ForeignKeyConstraint(['codigo_postal_id', 'pais_id'], ['codigo_postal.id', 'codigo_postal.pais_id']),
    )
    ciudad_id = db.Column(db.Integer, primary_key=True)
    codigo_postal_id = db.Column(db.Integer, primary_key=True)
    pais_id = db.Column(db.Integer, nullable=False)


class CodigoPostal(db.Model):
    __tablename__ = 'codigo_postal'
    __table_args__ = (db.UniqueConstraint('pais_id', 'codigoPostal'), db.UniqueConstraint('id', 'pais_id'))
    id = db.Column(db.Integer, primary_key=True)
    codigoPostal = db.Column(db.String(20), nullable=False)
    pais_id = db.Column(db.Integer, db.ForeignKey('geo_pais.id'))

    @classmethod
    def crear_tabla_si_no_existe(cls):
        insp = inspect(db.engine)
        if not insp.has_table(cls.__tablename__):
            db.create_all()


class MerShema(ma.Schema):
    class Meta:       
        fields =("id", "codigoPostal", "pais_id")# Campos a serializar



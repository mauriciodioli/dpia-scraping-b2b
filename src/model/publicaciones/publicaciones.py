from flask import Blueprint
from utils.db import db, ma
from model.idioma import Idioma
from sqlalchemy import inspect
from sqlalchemy.orm import relationship
from .publicacion_idempotencia import PublicacionIdempotencia
from sqlalchemy import Column, Integer, String, ForeignKey
from marshmallow_sqlalchemy import SQLAlchemyAutoSchema




publicaciones = Blueprint('publicaciones', __name__)

class Publicacion(db.Model):
    __tablename__ = 'publicacion'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('usuarios.id'))   
    titulo = db.Column(db.String(120), nullable=False)
    texto = db.Column(db.Text, nullable=False)
    correo_electronico = db.Column(db.String(120), nullable=False)
    descripcion = db.Column(db.String(1000), nullable=False)
    color_texto = db.Column(db.String(120), nullable=False)
    color_titulo = db.Column(db.String(120), nullable=False)
    fecha_creacion = db.Column(db.DateTime)
    estado = db.Column(db.String(120), nullable=False)
    botonCompra = db.Column(db.Boolean, default=False)
    imagen = db.Column(db.String(2048), nullable=True)
    pagoOnline = db.Column(db.Boolean, default=True)
    afiliado_link = db.Column(db.String(500), nullable=True)
    # NUEVOS CAMPOS
    precio = db.Column(db.Float, nullable=True)
    moneda = db.Column(db.String(50), nullable=True)
    cal_link = db.Column(db.String(255), nullable=True)
    citas_enabled = db.Column(db.Boolean, nullable=True, default=False)
    

    idempotencias = relationship(PublicacionIdempotencia, back_populates='publicacion',
                                 passive_deletes='all')

    def __repr__(self):
        return f"Publicacion(id={self.id}, user_id={self.user_id}, titulo={self.titulo})"

    @classmethod
    def crear_tabla_publicacion(cls):
        insp = inspect(db.engine)
        if not insp.has_table(cls.__tablename__):
            db.create_all()
            
class PublicacionIdioma(db.Model):
    __tablename__ = 'publicacion_idioma'
    __table_args__ = (db.UniqueConstraint('publicacion_id', 'idioma_id'),)
    id = db.Column(db.Integer, primary_key=True)
    publicacion_id = db.Column(db.Integer, db.ForeignKey('publicacion.id'), nullable=False)
    idioma_id = db.Column(db.Integer, db.ForeignKey(Idioma.id), nullable=False)
    indicado_comunicacion = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=db.func.now())


class MerShema(SQLAlchemyAutoSchema):
    class Meta:
        model = Publicacion  # Indica que este esquema está basado en el modelo Image
        load_instance = True  # Permite que las instancias de modelos se carguen directamente
        sqla_session = db.session  # Si usas un `db.session` específico, configúralo aquí

# Instancia del esquema
mer_schema = MerShema()

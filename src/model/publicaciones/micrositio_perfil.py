"""Lectura ORM de la dirección pública del micrositio, que administra Bot421.

La tabla ya existe. Se declaran solo las columnas que B2B consulta y con metadata propia, para que
ningún `db.create_all()` la cree con esta definición parcial.
"""
from sqlalchemy import Column, Integer, MetaData, String
from sqlalchemy.orm import registry

Base = registry(metadata=MetaData()).generate_base()


class MicrositioPerfil(Base):
    __tablename__ = 'micrositio_perfil'
    publicacion_id = Column(Integer, primary_key=True)
    slug = Column(String(80))

"""Punto de entrada de la aplicación Flask DPIA."""
from flask import Flask

import config
from model import ma
from routes import auth_bp, main_bp
from routes.catalog_routes import catalog_bp
from routes.query_routes import query_bp
from utils.db import db


def create_app():
    app = Flask(__name__)
    app.config.from_object(config)

    from services.scraping_quota import MySQLScrapingQuota
    app.extensions["scraping_quota"] = MySQLScrapingQuota()

    db.init_app(app)
    ma.init_app(app)

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    from routes.bot421_auth_routes import bot421_auth
    app.register_blueprint(bot421_auth)
    app.register_blueprint(catalog_bp)
    app.register_blueprint(query_bp)
    from routes.intent_routes import intent_bp
    app.register_blueprint(intent_bp)
    from routes.agent_routes import agent_bp
    app.register_blueprint(agent_bp)
    from routes.agent_pause_routes import pause_bp
    app.register_blueprint(pause_bp)
    from routes.agent_task_routes import task_bp
    app.register_blueprint(task_bp)
    from routes.agent_delete_routes import delete_bp
    app.register_blueprint(delete_bp)
    from routes.office_routes import office_bp
    app.register_blueprint(office_bp)
    from controllers.publicaciones import publicaciones
    app.register_blueprint(publicaciones)

    from model.logs import logs, init_request_logging
    app.register_blueprint(logs)
    init_request_logging(app)

    return app


app = create_app()

if __name__ == "__main__":
    from services.base44_images import start_image_worker
    start_image_worker(app)
    # The persistent worker is already started above. Do not fork a second
    # worker via the Werkzeug reloader.
    app.run(debug=app.config["DEBUG"], use_reloader=False,
            host=app.config["HOST"], port=app.config["PORT"])

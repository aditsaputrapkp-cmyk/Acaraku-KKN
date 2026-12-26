from app import create_app
from turso_db import connect_turso


app = create_app({"COOKIE_SECURE": True}, database_connector=connect_turso)

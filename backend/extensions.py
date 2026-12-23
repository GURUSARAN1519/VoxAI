from flask_bcrypt import Bcrypt
from flask_wtf.csrf import CSRFProtect
from database.database import db

bcrypt = Bcrypt()
csrf = CSRFProtect()

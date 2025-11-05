import mysql.connector
from mysql.connector import Error
import logging
from config import Config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_sql_connection():
    """
    Create and return a MySQL database connection using environment variables
    """
    try:
        connection = mysql.connector.connect(
            host=Config.DB_HOST,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD,
            database=Config.DB_NAME,
            port=Config.DB_PORT,
            autocommit=False,
            pool_name="mypool",
            pool_size=5,
            pool_reset_session=True,
            connect_timeout=10
        )
        
        if connection.is_connected():
            logger.info("Successfully connected to MySQL database")
            return connection
    except Error as e:
        logger.error(f"Error connecting to MySQL database: {e}")
        raise
    
    return None

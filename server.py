from flask import Flask, request, jsonify, session, g, send_from_directory, send_file
from mysql.connector import Error
from io import BytesIO
import mysql.connector
import json
import os
import uuid
import cv2
import io
import hashlib
import numpy as np
import base64

# Import all DAO and utility modules
import sign_up
import log_in
import products_dao
import orders_dao
import uom_dao
import app_consumer_functions
import filter_by_loc
import location_setter
import products_whole_dao
import cart_whole_dao
import transactions
import transactions_ret_to_manu
import transactions_whole_to_manu
import transactions_ret_to_whole
import products_manu_dao
import cart_manu_dao
from qr_code_generator import generate_qr_code
from qr_code_scanner import scan_qr_codes
from pyzbar import pyzbar
from flask_cors import CORS
from datetime import datetime
from dateutil import parser
import traceback
import razorpay
import logging

# Import config
from config import Config

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Razorpay client
razorpay_client = razorpay.Client(auth=(Config.RAZORPAY_KEY_ID, Config.RAZORPAY_KEY_SECRET))

app = Flask(__name__)
CORS(app, origins=Config.CORS_ORIGINS.split(',') if Config.CORS_ORIGINS != '*' else '*')
app.secret_key = Config.SECRET_KEY
app.config['MAX_CONTENT_LENGTH'] = Config.MAX_CONTENT_LENGTH

os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)

global_qr_data = {}

# Database connection
def get_db():
    """Get database connection for request context"""
    if 'db' not in g:
        try:
            g.db = mysql.connector.connect(
                host=Config.DB_HOST,
                user=Config.DB_USER,
                password=Config.DB_PASSWORD,
                database=Config.DB_NAME,
                port=Config.DB_PORT,
                autocommit=False
            )
        except Exception as e:
            logger.error(f"Database connection failed: {e}")
            raise
    return g.db

@app.teardown_appcontext
def close_connection(exception):
    """Close database connection after request"""
    db = g.pop('db', None)
    if db is not None:
        db.close()

# Error handlers
@app.errorhandler(500)
def internal_error(error):
    logger.error(f"Internal server error: {error}")
    return jsonify({'error': 'Internal server error'}), 500

@app.errorhandler(404)
def not_found(error):
    return jsonify({'error': 'Resource not found'}), 404

@app.errorhandler(413)
def request_entity_too_large(error):
    return jsonify({'error': 'File too large'}), 413

# Health check endpoint
@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint for AWS load balancer"""
    try:
        connection = get_db()
        if connection.is_connected():
            return jsonify({'status': 'healthy', 'database': 'connected'}), 200
        else:
            return jsonify({'status': 'unhealthy', 'database': 'disconnected'}), 503
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return jsonify({'status': 'unhealthy', 'error': str(e)}), 503

# Products retailer endpoints
@app.route('/getUOM', methods=['GET'])
def get_uom():
    try:
        connection = get_db()
        response = uom_dao.get_uoms(connection)
        return jsonify(response), 200
    except Exception as e:
        logger.error(f"Error in get_uom: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/getProducts', methods=['POST'])
def get_products():
    try:
        connection = get_db()
        request_payload = request.json
        
        if not request_payload or 'user_id' not in request_payload:
            return jsonify({'error': 'user_id is required'}), 400
            
        user_id = request_payload['user_id']
        response = products_dao.get_all_products(connection, user_id)
        return jsonify(response), 200
    except Exception as e:
        logger.error(f"Error in get_products: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/insertProduct', methods=['POST'])
def insert_product():
    try:
        connection = get_db()
        
        if 'data' not in request.form:
            return jsonify({'error': 'data field is required'}), 400
            
        request_payload = json.loads(request.form['data'])
        user_id = request_payload.get('user_id')
        
        if not user_id:
            return jsonify({'error': 'user_id is required'}), 400

        product_id = products_dao.insert_new_product(connection, request_payload, user_id)
        return jsonify({'product_id': product_id}), 201
    except Exception as e:
        logger.error(f"Error in insert_product: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/deleteProduct/<int:product_id>', methods=['DELETE'])
def delete_product(product_id):
    try:
        connection = get_db()
        return_id = products_dao.delete_product(connection, product_id)
        return jsonify({'success': True, 'product_id': return_id}), 200
    except Exception as e:
        logger.error(f"Error in delete_product: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/editProduct', methods=['POST'])
def edit_product():
    try:
        connection = get_db()
        
        if 'data' not in request.form:
            return jsonify({'error': 'data field is required'}), 400
            
        request_payload = json.loads(request.form['data'])
        
        if 'product_id' not in request_payload:
            return jsonify({'error': 'product_id is required'}), 400

        product_id = request_payload['product_id']
        updated_product = {
            'name': request_payload.get('name'),
            'price_per_unit': request_payload.get('price_per_unit'),
            'quantity_of_uom': request_payload.get('quantity_of_uom'),
            'category': request_payload.get('category'),
            'shelf_num': request_payload.get('shelf_num'),
            'picture_of_the_prod': request_payload.get('picture_of_the_prod'),
            'description': request_payload.get('description'),
            'expiry_date': request_payload.get('expiry_date')
        }

        rows_affected = products_dao.edit_product(connection, product_id, updated_product)
        return jsonify({'success': rows_affected > 0, 'rows_affected': rows_affected}), 200
    except Exception as e:
        logger.error(f"Error in edit_product: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/addCartToProducts', methods=['POST'])
def add_cart_products_route():
    try:
        connection = get_db()
        request_payload = request.json
        
        if not request_payload:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = request_payload.get('cart_id')
        user_id = request_payload.get('user_id')
        
        if not cart_id or not user_id:
            return jsonify({'error': 'cart_id and user_id are required'}), 400

        inserted_product_ids = products_dao.add_cart_products(connection, cart_id, user_id)
        return jsonify({'inserted_product_ids': inserted_product_ids}), 200
    except Exception as e:
        logger.error(f"Error in add_cart_products_route: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/addCartToProductsWholeInventory', methods=['POST'])
def add_cart_products_to_inventory_route_whole():
    try:
        connection = get_db()
        request_payload = request.json
        
        if not request_payload:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = request_payload.get('cart_id')
        user_id = request_payload.get('user_id')
        
        if not cart_id or not user_id:
            return jsonify({'error': 'cart_id and user_id are required'}), 400

        inserted_product_ids = products_dao.add_cart_products_whole(connection, cart_id, user_id)
        return jsonify({'inserted_product_ids': inserted_product_ids}), 200
    except Exception as e:
        logger.error(f"Error in add_cart_products_to_inventory_route_whole: {e}")
        return jsonify({'error': str(e)}), 500

# Orders endpoints
@app.route('/getAllOrders', methods=['POST'])
def get_all_orders_route():
    try:
        connection = get_db()
        request_data = request.get_json()
        
        if not request_data:
            return jsonify({'error': 'Request body is required'}), 400

        user_id = request_data.get('user_id')
        if not user_id:
            return jsonify({'error': 'user_id is required'}), 400

        response_data = orders_dao.get_all_orders(connection, user_id)
        return jsonify(response_data), 200
    except Exception as e:
        logger.error(f"Error in get_all_orders_route: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/insertOrder', methods=['POST'])
def insert_order():
    try:
        connection = get_db()
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        user_id = data.get('user_id')
        order_details = data.get('order_details')
        customer_name = data.get('customer_name')
        phone_num = data.get('phone_num')
        status = data.get('status')

        if not all([user_id, order_details, customer_name, phone_num, status]):
            return jsonify({'error': 'Missing required fields'}), 400

        order = {
            'customer_name': customer_name,
            'phone_num': phone_num,
            'status': status,
            'order_details': order_details
        }

        order_id = orders_dao.insert_order(connection, order, user_id)

        if isinstance(order_id, str):
            return jsonify({'error': order_id}), 500

        return jsonify({'message': 'Order created successfully', 'order_id': order_id}), 201
    except Exception as e:
        logger.error(f"Error in insert_order: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/updateOrder', methods=['POST'])
def update_order_route():
    try:
        request_payload = request.json
        
        if not request_payload:
            return jsonify({'error': 'Request body is required'}), 400
            
        logger.info(f'Received payload: {request_payload}')

        order_id = request_payload.get('order_id')
        if not order_id:
            return jsonify({'error': 'Order ID is missing'}), 400

        connection = get_db()
        updated_order_id = orders_dao.update_order(connection, order_id, request_payload)
        logger.info(f'Order updated successfully: {updated_order_id}')

        if isinstance(updated_order_id, str) and "error" in updated_order_id.lower():
            return jsonify({'error': updated_order_id}), 500

        return jsonify({'order_id': updated_order_id}), 200
    except Exception as e:
        logger.error(f"Error in update_order_route: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/delete_order/<int:order_id>', methods=['DELETE'])
def delete_order_route(order_id):
    try:
        connection = get_db()
        result = orders_dao.delete_order(connection, order_id)
        return jsonify({'message': result}), 200
    except Exception as e:
        logger.error(f"Error in delete_order_route: {e}")
        return jsonify({'error': str(e)}), 500

# Razorpay payment endpoints
@app.route('/update_order_status_website', methods=['POST'])
def update_order_status_website():
    try:
        data = request.json
        if not data or 'order_id' not in data:
            return jsonify({'status': 'failure', 'message': 'Missing order_id in request'}), 400

        order_id = data.get('order_id')
        connection = get_db()
        cursor = connection.cursor()

        update_query = "UPDATE orders_table SET status = 'paid' WHERE order_id = %s"
        cursor.execute(update_query, (order_id,))
        connection.commit()

        if cursor.rowcount == 0:
            return jsonify({'status': 'failure', 'message': 'Order ID not found'}), 404

        return jsonify({'status': 'success', 'message': f'Order ID {order_id} status updated to paid'}), 200
    except Exception as e:
        logger.error(f"Error in update_order_status_website: {e}")
        return jsonify({'status': 'failure', 'message': 'Internal server error'}), 500
    finally:
        if 'cursor' in locals():
            cursor.close()

@app.route('/create_razorpay_order_website', methods=['POST'])
def create_razorpay_order_website():
    try:
        connection = get_db()
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        order = data.get('order')
        user_id = data.get('user_id')

        if not order or not user_id:
            return jsonify({'error': 'Missing order or user details'}), 400

        response = transactions.razorpay_order_consumer(connection, order, user_id)

        if isinstance(response, str):
            return jsonify({'error': response}), 400

        return jsonify(response), 200
    except Exception as e:
        logger.error(f"Error in create_razorpay_order_website: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/confirm_order_payment_website', methods=['POST'])
def confirm_order_payment_website():
    try:
        connection = get_db()
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        razorpay_payment_id = data.get('razorpay_payment_id')
        razorpay_order_id = data.get('razorpay_order_id')
        razorpay_signature = data.get('razorpay_signature')
        temp_order_data = data.get('temp_order_data')

        if not all([razorpay_payment_id, razorpay_order_id, razorpay_signature]):
            return jsonify({'error': 'Missing Razorpay payment details'}), 400

        try:
            razorpay_client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature
            })
        except razorpay.errors.SignatureVerificationError:
            return jsonify({'error': 'Razorpay signature verification failed'}), 400

        order_id = transactions.insert_order_to_database(connection, temp_order_data, razorpay_order_id, razorpay_payment_id)
        return jsonify({'message': 'Payment successful and order created', 'order_id': order_id}), 201
    except Exception as e:
        logger.error(f"Error in confirm_order_payment_website: {e}")
        if 'connection' in locals():
            connection.rollback()
        return jsonify({'error': str(e)}), 500

# Login and signup endpoints
@app.route('/login', methods=['POST'])
def login_route():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        username = data.get('username')
        password = data.get('password')

        if not username or not password:
            return jsonify({'error': 'Missing required fields'}), 400

        connection = get_db()
        result = log_in.log_in(connection, username, password)

        if result['status'] == 'success':
            return jsonify({'message': 'Login successful', 'unique_user_id': result['unique_user_id']}), 200
        else:
            return jsonify({'error': result['message']}), 401
    except Exception as e:
        logger.error(f"Error in login_route: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/signup', methods=['POST'])
def signup_route():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        username = data.get('username')
        password = data.get('password')
        user_type = data.get('user_type')
        metamask_add = data.get('metamask_add')
        user_lat = data.get('user_lat')
        user_long = data.get('user_long')

        if not all([username, password, user_type, user_lat, user_long]):
            return jsonify({'error': 'Missing required fields'}), 400

        connection = get_db()
        result = sign_up.sign_up(connection, username, password, user_type, metamask_add, user_lat, user_long)

        if "Error" in result:
            return jsonify({'error': result}), 400
        else:
            return jsonify({'message': result}), 201
    except Exception as e:
        logger.error(f"Error in signup_route: {e}")
        return jsonify({'error': str(e)}), 500

# # OCR endpoints
# @app.route('/extractFromDoc', methods=['POST'])
# def extract_from_doc():
#     try:
#         if 'file_format' not in request.form or 'file' not in request.files:
#             return jsonify({'error': 'file_format and file are required'}), 400
            
#         file_format = request.form.get('file_format')
#         file = request.files['file']

#         file_path = os.path.join(Config.UPLOAD_FOLDER, str(uuid.uuid4()) + ".pdf")
#         file.save(file_path)

#         from submit import submit
#         data, error = submit(file_path, file_format)

#         if os.path.exists(file_path):
#             os.remove(file_path)

#         if error:
#             return jsonify({'status': 'error', 'message': error}), 500

#         return jsonify({'message': data}), 201
#     except Exception as e:
#         logger.error(f"Error in extract_from_doc: {e}")
#         return jsonify({'error': str(e)}), 500

# QR code endpoints
@app.route('/generate_qr', methods=['POST'])
def generate_qr():
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        cart_id = data.get('cart_id')

        if not cart_id or cart_id.strip() == "":
            return jsonify({'error': 'Cart ID is required and cannot be empty'}), 400

        receivers_addressM = data.get('receivers_addressM')
        receivers_addressW = data.get('receivers_addressW')
        receivers_addressR = data.get('receivers_addressR')
        date = data.get('date')

        img_byte_arr, encryption_key = generate_qr_code(
            cart_id, receivers_addressM, receivers_addressW, receivers_addressR, date
        )

        if not encryption_key:
            return jsonify({'error': 'Failed to generate encryption key'}), 500

        img_byte_arr.seek(0)
        img_binary_data = img_byte_arr.read()

        if not img_binary_data:
            return jsonify({'error': 'Failed to generate QR image'}), 500

        connection = None
        cursor = None

        try:
            connection = get_db()
            if not connection.is_connected():
                return jsonify({'error': 'Failed to establish database connection'}), 500

            cursor = connection.cursor()

            query_check = "SELECT COUNT(*) FROM encryption_keys WHERE cart_id = %s"
            cursor.execute(query_check, (cart_id,))
            result = cursor.fetchone()

            if result[0] > 0:
                return jsonify({
                    'error': f'QR already exists! Cannot generate QR for cart id: {cart_id} again! If some mistake was made, generate another QR.'
                }), 401

            query_insert = "INSERT INTO encryption_keys (cart_id, encryption_key, qr_image) VALUES (%s, %s, %s)"
            cursor.execute(query_insert, (cart_id, encryption_key, img_binary_data))
            connection.commit()

        except mysql.connector.Error as db_error:
            if connection and connection.is_connected():
                connection.rollback()
            logger.error(f"MySQL Error: {db_error}")
            return jsonify({'error': 'Database error occurred'}), 500

        finally:
            if cursor:
                cursor.close()

        img_byte_arr.seek(0)
        return send_file(img_byte_arr, mimetype='image/png'), 200

    except Exception as e:
        logger.error(f"Error in generate_qr: {e}")
        return jsonify({'error': 'Failed to process request'}), 500

@app.route('/scan_qr', methods=['GET'])
def scan_qr():
    try:
        url = Config.QR_SCAN_URL
        qr_data = scan_qr_codes(url)
        global global_qr_data
        global_qr_data = qr_data

        if qr_data is not None:
            return jsonify({'qr_data': qr_data}), 200
        else:
            return jsonify({'error': 'No QR code detected or video stream error'}), 500
    except Exception as e:
        logger.error(f"Error in scan_qr: {e}")
        return jsonify({'error': f'Error scanning QR code: {str(e)}'}), 500

@app.route('/get_qr_data', methods=['GET'])
def get_qr_data():
    try:
        if global_qr_data:
            return jsonify({'qr_data': global_qr_data}), 200
        else:
            return jsonify({'error': 'No QR data available'}), 404
    except Exception as e:
        logger.error(f"Error in get_qr_data: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/fetch_qr_data', methods=['POST'])
def fetch_qr_data():
    try:
        data = request.get_json()

        if not data or 'cart_id' not in data:
            return jsonify({'error': 'Missing cart_id in the request'}), 400

        cart_id = data.get('cart_id')

        connection = get_db()
        if connection.is_connected():
            logger.info("SQL connection established")
            cursor = connection.cursor()

            query = "SELECT qr_image FROM encryption_keys WHERE cart_id = %s"
            cursor.execute(query, (cart_id,))
            result = cursor.fetchone()

            if not result:
                return jsonify({'error': 'No data found for the given cart_id'}), 404

            (qr_code_image,) = result

            if qr_code_image:
                image_bytes_io = BytesIO(qr_code_image)
                image_bytes_io.seek(0)

                return send_file(
                    image_bytes_io,
                    mimetype='image/png',
                    as_attachment=False,
                    download_name=f"{cart_id}_qr.png"
                )

            return jsonify({'error': 'No QR code image found for the given cart_id'}), 404

    except Exception as e:
        logger.error(f"Error in fetch_qr_data: {e}")
        return jsonify({'error': f'Failed to fetch QR data: {str(e)}'}), 500
    finally:
        if 'cursor' in locals():
            cursor.close()

# Products manufacturer endpoints
@app.route('/getProductsManu', methods=['POST'])
def get_products_manu():
    try:
        connection = get_db()
        request_payload = request.json
        
        if not request_payload or 'user_id' not in request_payload:
            return jsonify({'error': 'user_id is required'}), 400
            
        user_id = request_payload['user_id']
        response = products_manu_dao.get_all_products_manu(connection, user_id)
        return jsonify(response), 200
    except Exception as e:
        logger.error(f"Error in get_products_manu: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/insertProductManu', methods=['POST'])
def insert_product_manu():
    try:
        connection = get_db()
        
        if 'data' not in request.form:
            return jsonify({'error': 'data field is required'}), 400
            
        request_payload = json.loads(request.form['data'])
        user_id = request_payload.get('user_id')
        
        if not user_id:
            return jsonify({'error': 'user_id is required'}), 400

        product_id = products_manu_dao.insert_new_product_manu(connection, request_payload, user_id)
        return jsonify({'product_id': product_id}), 201
    except Exception as e:
        logger.error(f"Error in insert_product_manu: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/deleteProductManu/<int:product_id>', methods=['DELETE'])
def delete_product_manu(product_id):
    try:
        connection = get_db()
        return_id = products_manu_dao.delete_product_manu(connection, product_id)
        return jsonify({'success': True, 'product_id': return_id}), 200
    except Exception as e:
        logger.error(f"Error in delete_product_manu: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/editProductManu', methods=['POST'])
def edit_product_manu():
    try:
        connection = get_db()
        
        if 'data' not in request.form:
            return jsonify({'error': 'data field is required'}), 400
            
        request_payload = json.loads(request.form['data'])

        if 'product_id' not in request_payload:
            return jsonify({'error': 'product_id is required'}), 400

        product_id = request_payload['product_id']
        updated_product = {
            'name': request_payload.get('name'),
            'price_per_unit': request_payload.get('price_per_unit'),
            'quantity_of_uom': request_payload.get('quantity_of_uom'),
            'category': request_payload.get('category'),
            'shelf_num': request_payload.get('shelf_num'),
            'description': request_payload.get('description'),
            'expiry_date': request_payload.get('expiry_date')
        }

        rows_affected = products_manu_dao.edit_product_manu(connection, product_id, updated_product)
        return jsonify({'success': rows_affected > 0, 'rows_affected': rows_affected}), 200
    except Exception as e:
        logger.error(f"Error in edit_product_manu: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

# Transactions for retailer to manufacturer
@app.route('/get_all_transactions_retailer', methods=['POST'])
def get_all_transactions_route_retailer():
    try:
        connection = get_db()
        request_data = request.get_json()

        if not request_data:
            return jsonify({'error': 'Request body is required'}), 400

        user_id = request_data.get('user_id')
        if not user_id:
            return jsonify({'error': 'user_id is required'}), 400

        response_data = transactions_ret_to_manu.get_all_orders_retailer(connection, user_id)
        return jsonify(response_data), 200
    except Exception as e:
        logger.error(f"Error in get_all_transactions_route_retailer: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/get_all_transactions_manu', methods=['POST'])
def get_all_transactions_route_manu():
    try:
        connection = get_db()
        request_data = request.get_json()

        if not request_data:
            return jsonify({'error': 'Request body is required'}), 400

        manu_id = request_data.get('manu_id')
        if not manu_id:
            return jsonify({'error': 'manu_id is required'}), 400

        response_data = transactions_ret_to_manu.get_all_orders_manu(connection, manu_id)
        return jsonify(response_data), 200
    except Exception as e:
        logger.error(f"Error in get_all_transactions_route_manu: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/insert_transaction', methods=['POST'])
def insert_transaction():
    try:
        connection = get_db()
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        user_id = data.get('user_id')
        order_details = data.get('order_details')
        customer_name = data.get('customer_name')
        phone_num = data.get('phone_num')
        manu_id = data.get('manu_id')

        if not all([user_id, order_details, customer_name, phone_num]):
            return jsonify({'error': 'Missing required fields'}), 400

        order = {
            'customer_name': customer_name,
            'phone_num': phone_num,
            'order_details': order_details
        }

        order_id = transactions_ret_to_manu.insert_transaction_to_manu(connection, order, user_id, manu_id)

        if isinstance(order_id, str):
            return jsonify({'error': order_id}), 500

        return jsonify({'message': 'Order created successfully', 'order_id': order_id}), 201
    except Exception as e:
        logger.error(f"Error in insert_transaction: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/delete_transaction/<int:order_id>', methods=['DELETE'])
def delete_transaction_route(order_id):
    try:
        connection = get_db()

        if not order_id:
            return jsonify({'error': 'Missing required parameter: order_id'}), 400

        message = transactions_ret_to_manu.delete_transaction(connection, order_id)
        return jsonify({'message': message}), 200
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 404
    except Exception as e:
        logger.error(f"Error in delete_transaction_route: {e}")
        return jsonify({'error': 'An unexpected error occurred', 'details': str(e)}), 500

@app.route('/get_manufacturer_users', methods=['GET'])
def get_manufacturer_users():
    try:
        connection = get_db()
        user_dict = transactions_ret_to_manu.get_all_manufacturers(connection)
        return jsonify(user_dict), 200
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 404
    except Exception as e:
        logger.error(f"Error in get_manufacturer_users: {e}")
        return jsonify({'error': 'An unexpected error occurred', 'details': str(e)}), 500

@app.route('/get_wholesaler_users', methods=['GET'])
def get_wholesaler_users():
    try:
        connection = get_db()
        user_dict = transactions_ret_to_whole.get_all_wholesaler(connection)
        return jsonify(user_dict), 200
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 404
    except Exception as e:
        logger.error(f"Error in get_wholesaler_users: {e}")
        return jsonify({'error': 'An unexpected error occurred', 'details': str(e)}), 500

@app.route('/get_name_of_retailer_by_user_id', methods=['POST'])
def get_user_by_generated_id():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        connection = get_db()
        user_id = data.get('user_id')

        if not user_id:
            return jsonify({'error': 'Missing required parameter: user_id'}), 400

        user_id = transactions_ret_to_manu.get_user_id_by_user_id(connection, user_id)
        return jsonify({'user_id': user_id}), 200
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 404
    except Exception as e:
        logger.error(f"Error in get_user_by_generated_id: {e}")
        return jsonify({'error': 'An unexpected error occurred', 'details': str(e)}), 500

# Cart page endpoints
@app.route('/add_to_cart', methods=['POST'])
def add_to_cart():
    try:
        connection = get_db()
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = data.get('cart_id')
        products = data.get('products')
        user_id = data.get('user_id')
        order_id = data.get('order_id')
        order_type = data.get('order_type')

        if not cart_id or not products:
            return jsonify({'error': 'Invalid data'}), 400

        result = cart_manu_dao.add_products_to_cart(connection, cart_id, products, user_id, order_id, order_type)

        if isinstance(result, str):
            return jsonify({'error': result}), 500

        return jsonify({'message': 'Products added to cart successfully', 'rows_affected': result}), 200
    except Exception as e:
        logger.error(f"Error in add_to_cart: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/get_meta_add_for_qr', methods=['POST'])
def get_meta_add_for_qr():
    db = None
    cursor = None
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = data.get('cart_id')
        if not cart_id:
            return jsonify({'error': 'cart_id is required'}), 400

        db = get_db()
        cursor = db.cursor(dictionary=True, buffered=True)

        cursor.execute("SELECT order_id, order_type FROM cart_manu WHERE cart_id = %s", (cart_id,))
        cart_data = cursor.fetchone()
        if not cart_data:
            return jsonify({'error': 'No data found for the given cart_id'}), 404

        order_id = cart_data['order_id']
        order_type = cart_data['order_type']

        if order_type == 'wholesaler':
            query = "SELECT user_id, manu_id FROM whole_to_manu WHERE order_id = %s"
        elif order_type == 'retailer':
            query = "SELECT user_id, manu_id FROM retailer_to_manu WHERE order_id = %s"
        else:
            return jsonify({'error': 'Invalid order_type'}), 400

        cursor.execute(query, (order_id,))
        user_data = cursor.fetchone()
        if not user_data:
            return jsonify({'error': 'No user/manufacturer data found for the given order_id'}), 404

        user_id = user_data['user_id']
        manu_id = user_data['manu_id']

        cursor.execute(
            "SELECT metamask_add, user_type FROM users WHERE generated_unique_id IN (%s, %s)",
            (user_id, manu_id)
        )
        metamask_data = cursor.fetchall()
        if not metamask_data:
            return jsonify({'error': 'No metamask address or user type data found'}), 404

        response = {entry['user_type']: entry['metamask_add'] for entry in metamask_data}
        return jsonify(response)

    except Exception as e:
        logger.error(f"Error in get_meta_add_for_qr: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        try:
            if cursor:
                cursor.close()
        except Exception:
            pass

@app.route('/get_meta_add_for_qr_whole', methods=['POST'])
def get_meta_add_for_qr_whole():
    db = None
    cursor = None
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        logger.info(f"data , {data}")
        cart_id = data.get('cart_id')
        if not cart_id:
            return jsonify({'error': 'cart_id is required'}), 400

        db = get_db()
        cursor = db.cursor(dictionary=True, buffered=True)

        cursor.execute("SELECT order_id FROM cart_whole WHERE cart_id = %s", (cart_id,))
        cart_data = cursor.fetchone()
        if not cart_data:
            return jsonify({'error': 'No data found for the given cart_id'}), 404

        order_id = cart_data['order_id']

        cursor.execute(
            "SELECT user_id, whole_id FROM retailer_to_whole WHERE order_id = %s",
            (order_id,)
        )
        user_data = cursor.fetchone()
        if not user_data:
            return jsonify({'error': 'No user data found for the given order_id'}), 404

        user_id = user_data['user_id']
        whole_id = user_data['whole_id']

        cursor.execute(
            "SELECT metamask_add, user_type FROM users WHERE generated_unique_id IN (%s, %s)",
            (user_id, whole_id)
        )
        metamask_data = cursor.fetchall()
        if not metamask_data:
            return jsonify({'error': 'No metamask address or user type data found'}), 404

        response = {entry['user_type']: entry['metamask_add'] for entry in metamask_data}
        return jsonify(response)

    except Exception as e:
        logger.error(f"Error in get_meta_add_for_qr_whole: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        try:
            if cursor:
                cursor.close()
        except Exception:
            pass

@app.route('/get_cart/<cart_id>', methods=['POST'])
def get_cart(cart_id):
    try:
        connection = get_db()
        request_payload = request.json

        if not request_payload or 'user_id' not in request_payload:
            return jsonify({'error': 'Missing user_id'}), 400

        user_id = request_payload['user_id']

        products = cart_manu_dao.get_cart_products(connection, cart_id, user_id)

        if isinstance(products, str):
            return jsonify({'error': products}), 500

        return jsonify({'cart_id': cart_id, 'user_id': user_id, 'products': products}), 200
    except Exception as e:
        logger.error(f"Error in get_cart: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/getCartsManu', methods=['POST'])
def get_cart_manu():
    try:
        request_payload = request.json
        
        if not request_payload or 'user_id' not in request_payload:
            return jsonify({'error': 'user_id is required'}), 400
            
        user_id = request_payload['user_id']
        connection = get_db()
        response = cart_manu_dao.get_all_cart_manu(connection, user_id)
        return jsonify(response), 200
    except Exception as e:
        logger.error(f"Error in get_cart_manu: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/deleteCartManu/<cart_id>', methods=['DELETE'])
def delete_cart_manu(cart_id):
    try:
        connection = get_db()
        return_id = cart_manu_dao.delete_cart(connection, cart_id)
        return jsonify({'success': True, 'cart_id': return_id}), 200
    except Exception as e:
        logger.error(f"Error in delete_cart_manu: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/add_transaction', methods=['POST'])
def add_transaction():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = data.get('cart_id')
        manu_add = data.get('manu_add')
        whole_add = data.get('whole_add')
        ret_add = data.get('ret_add')

        connection = get_db()

        if connection.is_connected():
            transactions.insert_transaction(connection, cart_id, manu_add, whole_add, ret_add)
            return jsonify({'message': 'Transaction added successfully!'}), 200
    except Exception as e:
        logger.error(f"Error in add_transaction: {e}")
        return jsonify({'error': str(e)}), 500

# Mobile App routes
@app.route('/login_app', methods=['POST'])
def login_route_app():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        username = data.get('username')
        password = data.get('password')

        if not username or not password:
            return jsonify({'error': 'Missing required fields'}), 400

        connection = get_db()
        result = app_consumer_functions.log_in(connection, username, password)
        logger.info(result)

        if result['status'] == 'success':
            return jsonify({'message': 'Login successful', 'unique_user_id': result['generated_unique_id']}), 200
        else:
            return jsonify({'error': result['message']}), 401
    except Exception as e:
        logger.error(f"Error in login_route_app: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/signup_app', methods=['POST'])
def signup_route_app():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        username = data.get('username')
        password = data.get('password')
        user_type = data.get('user_type')

        if not all([username, password, user_type]):
            return jsonify({'error': 'Missing required fields'}), 400

        connection = get_db()
        result = app_consumer_functions.sign_up(connection, username, password, user_type)

        if "Error" in result:
            return jsonify({'error': result}), 400
        else:
            return jsonify({'message': result}), 201
    except Exception as e:
        logger.error(f"Error in signup_route_app: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/get_retailers_within_radius', methods=['POST'])
def get_retailers_within_radius():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        radius = float(data.get('radius'))
        lat = float(data.get('lat'))
        lon = float(data.get('lon'))
        logger.info(f"Radius: {radius}, Lat: {lat}, Lon: {lon}")

        connection = get_db()
        result = filter_by_loc.get_users_within_radius(connection, radius, lat, lon)
        logger.info(result)

        return jsonify(result), 200
    except Exception as e:
        logger.error(f"Error in get_retailers_within_radius: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/get_orders/<int:user_id>', methods=['GET'])
def get_orders(user_id):
    try:
        connection = get_db()
        orders = app_consumer_functions.fetch_orders_by_user_id(connection, user_id)

        if "error" in orders:
            return jsonify({'status': 'failure', 'message': 'Failed to fetch orders'}), 500

        if not orders:
            return jsonify({'status': 'success', 'message': 'No orders found', 'data': []}), 200

        return jsonify({'status': 'success', 'data': orders}), 200
    except Exception as e:
        logger.error(f"Error in get_orders: {e}")
        return jsonify({'status': 'failure', 'error': str(e)}), 500

@app.route('/decode_qr', methods=['POST'])
def decode_qr():
    connection = None
    try:
        if 'image' not in request.files:
            return jsonify({'status': 'failure', 'message': 'No image file provided'}), 400

        connection = get_db()
        image_file = request.files['image']

        result, status_code = app_consumer_functions.decode_qr_from_image_file(connection, image_file)
        if status_code != 200:
            return jsonify(result), status_code

        decrypted_data = result["decrypted_data"]
        logger.info(decrypted_data)

        try:
            cart_id = decrypted_data.get("cart_id")
            if not cart_id:
                logger.info("invalid cart_id")
                return jsonify({'status': 'failure', 'message': 'Invalid cart ID'}), 400
        except (TypeError, ValueError):
            logger.info("invalid cart_id format")
            return jsonify({'status': 'failure', 'message': 'Invalid cart ID format'}), 400

        location_data = location_setter.get_location_from_met_add(connection, cart_id)
        return jsonify(location_data), 200

    except json.JSONDecodeError:
        logger.error("invalid qr data format")
        return jsonify({'status': 'failure', 'message': 'Invalid QR data format'}), 400
    except Exception as e:
        logger.error(f"Error in decode_qr: {e}")
        return jsonify({'status': 'failure', 'message': str(e)}), 500

@app.route('/insert_order_consumer', methods=['POST'])
def insert_order_consumer():
    try:
        connection = get_db()
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        consumer_id = data.get('consumer_id')
        user_id = data.get('user_id')
        order_details = data.get('order_details')
        customer_name = data.get('customer_name')
        phone_num = data.get('phone_num')
        payment_method = data.get('payment_method')

        if not all([user_id, order_details, customer_name, phone_num]):
            return jsonify({'error': 'Missing required fields'}), 400

        order = {
            'customer_name': customer_name,
            'phone_num': phone_num,
            'payment_method': payment_method,
            'order_details': order_details
        }

        order_id = app_consumer_functions.insert_order_consumer(connection, order, user_id, consumer_id)

        if isinstance(order_id, str):
            return jsonify({'error': order_id}), 500

        return jsonify({'message': 'Order created successfully', 'order_id': order_id}), 201
    except Exception as e:
        logger.error(f"Error in insert_order_consumer: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/update_order_status', methods=['POST'])
def update_order_status():
    try:
        data = request.json
        if not data or 'order_id' not in data:
            return jsonify({'status': 'failure', 'message': 'Missing order_id in request'}), 400

        order_id = data.get('order_id')
        connection = get_db()
        cursor = connection.cursor()

        update_query = "UPDATE orders_table SET status = 'paid' WHERE order_id = %s"
        cursor.execute(update_query, (order_id,))
        connection.commit()

        if cursor.rowcount == 0:
            return jsonify({'status': 'failure', 'message': 'Order ID not found'}), 404

        return jsonify({'status': 'success', 'message': f'Order ID {order_id} status updated to paid'}), 200
    except Exception as e:
        logger.error(f"Error in update_order_status: {e}")
        return jsonify({'status': 'failure', 'message': 'Internal server error'}), 500
    finally:
        if 'cursor' in locals():
            cursor.close()

@app.route('/create_razorpay_order', methods=['POST'])
def create_razorpay_order():
    try:
        connection = get_db()
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        order = data.get('order')
        user_id = data.get('user_id')
        consumer_id = data.get('consumer_id')
        logger.info(f"order:{order}")
        logger.info(f"user_id:{user_id}")
        logger.info(f"consumer_id:{consumer_id}")

        if not all([order, user_id, consumer_id]):
            return jsonify({'error': 'Missing order or user details'}), 400

        response = app_consumer_functions.razorpay_order_consumer(connection, order, user_id, consumer_id)
        logger.info(f"response: {response}")

        if isinstance(response, str):
            return jsonify({'error': response}), 400

        return jsonify(response), 200
    except Exception as e:
        logger.error(f"Error in create_razorpay_order: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/confirm_order_payment', methods=['POST'])
def confirm_order_payment():
    try:
        connection = get_db()
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        razorpay_payment_id = data.get('razorpay_payment_id')
        razorpay_order_id = data.get('razorpay_order_id')
        razorpay_signature = data.get('razorpay_signature')
        temp_order_data = data.get('temp_order_data')

        if not all([razorpay_payment_id, razorpay_order_id, razorpay_signature]):
            return jsonify({'error': 'Missing Razorpay payment details'}), 400

        try:
            razorpay_client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature
            })
        except razorpay.errors.SignatureVerificationError:
            return jsonify({'error': 'Razorpay signature verification failed'}), 400

        order_id = app_consumer_functions.insert_order_to_database(connection, temp_order_data, razorpay_order_id, razorpay_payment_id)
        return jsonify({'message': 'Payment successful and order created', 'order_id': order_id}), 201
    except Exception as e:
        logger.error(f"Error in confirm_order_payment: {e}")
        if 'connection' in locals():
            connection.rollback()
        return jsonify({'error': str(e)}), 500

# Driver endpoints
@app.route('/fetch_users', methods=['GET'])
def fetch_users():
    try:
        connection = get_db()
        if connection.is_connected():
            logger.info("SQL connection established")
            cursor = connection.cursor()

            query = """
                SELECT generated_unique_id, user_id
                FROM users
                WHERE user_type IN ('manufacturer', 'wholesaler')
            """
            cursor.execute(query)
            results = cursor.fetchall()

            if not results:
                return jsonify({'error': 'No users found with user_type manufacturer or wholesaler'}), 404

            users_data = [{"generated_unique_id": row[0], "user_id": row[1]} for row in results]
            return jsonify({'users': users_data}), 200
    except Exception as e:
        logger.error(f"Error in fetch_users: {e}")
        return jsonify({'error': f'Failed to fetch user data: {str(e)}'}), 500
    finally:
        if 'cursor' in locals():
            cursor.close()

@app.route('/login_driver', methods=['POST'])
def login_route_driver():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        username = data.get('username')
        password = data.get('password')

        if not username or not password:
            return jsonify({'error': 'Missing required fields'}), 400

        connection = get_db()
        result = app_consumer_functions.log_in(connection, username, password)

        if result['status'] == 'success':
            generated_unique_id = result['generated_unique_id']

            try:
                cursor = connection.cursor()

                query_update = """
                    UPDATE users_app
                    SET driver_online = 1
                    WHERE generated_unique_id = %s
                """
                cursor.execute(query_update, (generated_unique_id,))
                connection.commit()

                return jsonify({'message': 'Login successful', 'unique_user_id': generated_unique_id}), 200

            except Exception as e:
                connection.rollback()
                return jsonify({'error': f'Failed to update driver status: {str(e)}'}), 500
            finally:
                cursor.close()
        else:
            return jsonify({'error': result['message']}), 401
    except Exception as e:
        logger.error(f"Error in login_route_driver: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/logout_driver', methods=['POST'])
def logout_route_driver():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        generated_unique_id = data.get('generated_unique_id')

        if not generated_unique_id:
            return jsonify({'error': 'Missing required generated_unique_id field'}), 400

        connection = get_db()

        try:
            cursor = connection.cursor()

            query_update = """
                UPDATE users_app
                SET driver_occupied = 0, driver_online = 0
                WHERE generated_unique_id = %s
            """
            cursor.execute(query_update, (generated_unique_id,))
            connection.commit()

            return jsonify({'message': 'Logout successful'}), 200

        except Exception as e:
            connection.rollback()
            return jsonify({'error': f'Failed to update driver status: {str(e)}'}), 500
        finally:
            cursor.close()
    except Exception as e:
        logger.error(f"Error in logout_route_driver: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/set_driver_occupied_1', methods=['POST'])
def occupied_route_driver_1():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        generated_unique_id = data.get('generated_unique_id')

        if not generated_unique_id:
            return jsonify({'error': 'Missing required generated_unique_id field'}), 400

        connection = get_db()

        try:
            cursor = connection.cursor()

            query_update = """
                UPDATE users_app
                SET driver_occupied = 1
                WHERE generated_unique_id = %s
            """
            cursor.execute(query_update, (generated_unique_id,))
            connection.commit()

            return jsonify({'message': 'Driver occupied status updated'}), 200

        except Exception as e:
            connection.rollback()
            return jsonify({'error': f'Failed to update driver status: {str(e)}'}), 500
        finally:
            cursor.close()
    except Exception as e:
        logger.error(f"Error in occupied_route_driver_1: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/set_driver_occupied_0', methods=['POST'])
def occupied_route_driver_0():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        generated_unique_id = data.get('generated_unique_id')

        if not generated_unique_id:
            return jsonify({'error': 'Missing required generated_unique_id field'}), 400

        connection = get_db()

        try:
            cursor = connection.cursor()

            query_update = """
                UPDATE users_app
                SET driver_occupied = 0
                WHERE generated_unique_id = %s
            """
            cursor.execute(query_update, (generated_unique_id,))
            connection.commit()

            return jsonify({'message': 'Driver occupied status updated'}), 200

        except Exception as e:
            connection.rollback()
            return jsonify({'error': f'Failed to update driver status: {str(e)}'}), 500
        finally:
            cursor.close()
    except Exception as e:
        logger.error(f"Error in occupied_route_driver_0: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/set_driver_online_1', methods=['POST'])
def online_route_driver_1():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        generated_unique_id = data.get('generated_unique_id')

        if not generated_unique_id:
            return jsonify({'error': 'Missing required generated_unique_id field'}), 400

        connection = get_db()

        try:
            cursor = connection.cursor()

            query_update = """
                UPDATE users_app
                SET driver_online = 1
                WHERE generated_unique_id = %s
            """
            cursor.execute(query_update, (generated_unique_id,))
            connection.commit()

            return jsonify({'message': 'Driver online status updated'}), 200

        except Exception as e:
            connection.rollback()
            return jsonify({'error': f'Failed to update driver status: {str(e)}'}), 500
        finally:
            cursor.close()
    except Exception as e:
        logger.error(f"Error in online_route_driver_1: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/set_driver_online_0', methods=['POST'])
def online_route_driver_0():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        generated_unique_id = data.get('generated_unique_id')

        if not generated_unique_id:
            return jsonify({'error': 'Missing required generated_unique_id field'}), 400

        connection = get_db()

        try:
            cursor = connection.cursor()

            query_update = """
                UPDATE users_app
                SET driver_online = 0
                WHERE generated_unique_id = %s
            """
            cursor.execute(query_update, (generated_unique_id,))
            connection.commit()

            return jsonify({'message': 'Driver online status updated'}), 200

        except Exception as e:
            connection.rollback()
            return jsonify({'error': f'Failed to update driver status: {str(e)}'}), 500
        finally:
            cursor.close()
    except Exception as e:
        logger.error(f"Error in online_route_driver_0: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/fetch_drivers_online', methods=['POST'])
def fetch_drivers_online():
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        user_id = data.get('user_id')
        logger.info(user_id)

        if not user_id:
            return jsonify({'error': 'user_id is required'}), 400

        connection = get_db()
        cursor = connection.cursor()

        query = """
        SELECT generated_unique_id, user_name, driver_org_actual
        FROM users_app
        WHERE driver_org = %s AND driver_occupied = 0 AND driver_online = 1
        """
        cursor.execute(query, (user_id,))
        drivers = cursor.fetchall()

        cursor.close()

        drivers_list = [
            {'generated_unique_id': row[0], 'user_name': row[1], 'distributor_id': row[2]} for row in drivers
        ]

        logger.info(drivers_list)

        return jsonify({'drivers': drivers_list}), 200

    except Exception as e:
        logger.error(f"Error in fetch_drivers_online: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/assign_driver', methods=['POST'])
def assign_driver():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = data.get('cart_id')
        driver_id = data.get('driver_id')
        distributor_id = data.get('distributor_id')

        if not all([cart_id, driver_id, distributor_id]):
            return jsonify({'error': 'cart_id, driver_id and distributor_id are required'}), 400

        conn = get_db()
        if conn is None:
            return jsonify({'error': 'Database connection failed'}), 500

        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT driver_id FROM transactions WHERE cart_id = %s",
            (cart_id,)
        )
        result = cursor.fetchone()

        if result and result['driver_id']:
            existing_driver_id = result['driver_id']

            cursor.execute(
                "UPDATE users_app SET driver_occupied = 0 WHERE generated_unique_id = %s",
                (existing_driver_id,)
            )

        cursor.execute(
            "UPDATE transactions SET driver_id = %s, distributor_id = %s WHERE cart_id = %s",
            (driver_id, distributor_id, cart_id)
        )

        cursor.execute(
            "UPDATE users_app SET driver_occupied = 1 WHERE generated_unique_id = %s",
            (driver_id,)
        )

        conn.commit()
        cursor.close()

        return jsonify({'message': 'Driver assigned successfully'}), 200

    except Exception as e:
        logger.error(f"Error in assign_driver: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/delete_assignment', methods=['POST'])
def delete_assignment():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = data.get('cart_id')
        driver_id = data.get('driver_id')

        if not cart_id or not driver_id:
            return jsonify({'error': 'cart_id and driver_id are required'}), 400

        conn = get_db()
        if conn is None:
            return jsonify({'error': 'Database connection failed'}), 500

        cursor = conn.cursor()

        cursor.execute(
            "UPDATE transactions SET driver_id = NULL WHERE cart_id = %s",
            (cart_id,)
        )

        cursor.execute(
            "UPDATE users_app SET driver_occupied = 0 WHERE generated_unique_id = %s",
            (driver_id,)
        )

        conn.commit()
        cursor.close()

        return jsonify({'message': 'Driver assignment deleted successfully'}), 200

    except Exception as e:
        logger.error(f"Error in delete_assignment: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/fetch_drivers_assigned', methods=['POST'])
def fetch_drivers_assigned():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = data.get('cart_id')

        if not cart_id:
            return jsonify({'error': 'cart_id is required'}), 400

        conn = get_db()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT driver_id FROM transactions WHERE cart_id = %s", (cart_id,))
        transaction = cursor.fetchone()

        if not transaction:
            return jsonify({'error': 'No driver found for the given cart_id'}), 404

        driver_id = transaction['driver_id']

        cursor.execute("SELECT generated_unique_id, user_name FROM users_app WHERE generated_unique_id = %s", (driver_id,))
        driver_details = cursor.fetchone()

        if not driver_details:
            return jsonify({'error': 'Driver details not found'}), 404

        return jsonify(driver_details), 200

    except mysql.connector.Error as err:
        logger.error(f"Database error in fetch_drivers_assigned: {err}")
        return jsonify({'error': str(err)}), 500
    except Exception as e:
        logger.error(f"Error in fetch_drivers_assigned: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        if 'cursor' in locals():
            cursor.close()

@app.route('/fetch_notifications', methods=['POST'])
def fetch_notifications():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        driver_id = data.get('driver_id')

        if not driver_id:
            return jsonify({'error': 'driver_id is required'}), 400

        conn = get_db()
        if conn is None:
            return jsonify({'error': 'Database connection failed'}), 500

        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT cart_id, driver_id FROM transactions WHERE driver_id = %s",
            (driver_id,)
        )

        transactions = cursor.fetchall()

        if not transactions:
            cursor.close()
            return jsonify({'message': 'No notifications found for this driver'}), 200

        active_notifications = []
        for transaction in transactions:
            cart_id = transaction['cart_id']

            cursor.execute(
                "SELECT status FROM route_status WHERE cart_id = %s",
                (cart_id,)
            )
            status_result = cursor.fetchone()

            if status_result and status_result['status'] == 'ACTIVE':
                active_notifications.append(transaction)

        cursor.close()

        if active_notifications:
            return jsonify({'notifications': active_notifications}), 200
        else:
            return jsonify({'message': 'No active notifications found for this driver'}), 200

    except Exception as e:
        logger.error(f"Error in fetch_notifications: {e}")
        return jsonify({'error': str(e)}), 500

# Products wholesaler endpoints
@app.route('/getProductsWhole', methods=['POST'])
def get_products_whole():
    try:
        connection = get_db()
        request_payload = request.json
        
        if not request_payload or 'user_id' not in request_payload:
            return jsonify({'error': 'user_id is required'}), 400
            
        user_id = request_payload['user_id']
        response = products_whole_dao.get_all_products_whole(connection, user_id)
        return jsonify(response), 200
    except Exception as e:
        logger.error(f"Error in get_products_whole: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/insertProductWhole', methods=['POST'])
def insert_product_whole():
    try:
        connection = get_db()
        
        if 'data' not in request.form:
            return jsonify({'error': 'data field is required'}), 400
            
        request_payload = json.loads(request.form['data'])
        user_id = request_payload.get('user_id')
        
        if not user_id:
            return jsonify({'error': 'user_id is required'}), 400

        product_id = products_whole_dao.insert_new_product_whole(connection, request_payload, user_id)
        return jsonify({'product_id': product_id}), 201
    except Exception as e:
        logger.error(f"Error in insert_product_whole: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/deleteProductWhole/<int:product_id>', methods=['DELETE'])
def delete_product_whole(product_id):
    try:
        connection = get_db()
        return_id = products_whole_dao.delete_product_whole(connection, product_id)
        return jsonify({'success': True, 'product_id': return_id}), 200
    except Exception as e:
        logger.error(f"Error in delete_product_whole: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/editProductWhole', methods=['POST'])
def edit_product_whole():
    try:
        connection = get_db()
        
        if 'data' not in request.form:
            return jsonify({'error': 'data field is required'}), 400
            
        request_payload = json.loads(request.form['data'])

        if 'product_id' not in request_payload:
            return jsonify({'error': 'product_id is required'}), 400

        product_id = request_payload['product_id']
        updated_product = {
            'name': request_payload.get('name'),
            'price_per_unit': request_payload.get('price_per_unit'),
            'quantity_of_uom': request_payload.get('quantity_of_uom'),
            'category': request_payload.get('category'),
            'shelf_num': request_payload.get('shelf_num'),
            'description': request_payload.get('description'),
            'picture_of_the_prod': request_payload.get('picture_of_the_prod')
        }

        rows_affected = products_whole_dao.edit_product_whole(connection, product_id, updated_product)
        return jsonify({'success': rows_affected > 0, 'rows_affected': rows_affected}), 200
    except Exception as e:
        logger.error(f"Error in edit_product_whole: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/addCartToProductsWhole', methods=['POST'])
def add_cart_products_route_whole():
    try:
        connection = get_db()
        request_payload = request.json
        
        if not request_payload:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = request_payload.get('cart_id')
        user_id = request_payload.get('user_id')
        
        if not cart_id or not user_id:
            return jsonify({'error': 'cart_id and user_id are required'}), 400

        inserted_product_ids = products_whole_dao.add_cart_products(connection, cart_id, user_id)
        return jsonify({'inserted_product_ids': inserted_product_ids}), 200
    except Exception as e:
        logger.error(f"Error in add_cart_products_route_whole: {e}")
        return jsonify({'error': str(e)}), 500

# Transactions wholesaler to manufacturer
@app.route('/get_all_transactions_wholesaler', methods=['POST'])
def get_all_transactions_route_wholesaler():
    try:
        connection = get_db()
        request_data = request.get_json()

        if not request_data:
            return jsonify({'error': 'Request body is required'}), 400

        user_id = request_data.get('user_id')
        if not user_id:
            return jsonify({'error': 'user_id is required'}), 400

        response_data = transactions_whole_to_manu.get_all_orders_wholesaler(connection, user_id)
        return jsonify(response_data), 200
    except Exception as e:
        logger.error(f"Error in get_all_transactions_route_wholesaler: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/get_all_transactions_whole_for_manu', methods=['POST'])
def get_all_transactions_route_whole_for_manu():
    try:
        connection = get_db()
        request_data = request.get_json()

        if not request_data:
            return jsonify({'error': 'Request body is required'}), 400

        manu_id = request_data.get('manu_id')
        if not manu_id:
            return jsonify({'error': 'manu_id is required'}), 400

        response_data = transactions_whole_to_manu.get_all_orders_manu(connection, manu_id)
        return jsonify(response_data), 200
    except Exception as e:
        logger.error(f"Error in get_all_transactions_route_whole_for_manu: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/insert_transaction_whole_to_manu', methods=['POST'])
def insert_transaction_whole_to_manu():
    try:
        connection = get_db()
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        logger.info(data)

        user_id = data.get('user_id')
        order_details = data.get('order_details')
        customer_name = data.get('customer_name')
        phone_num = data.get('phone_num')
        manu_id = data.get('manu_id')

        if not all([user_id, order_details, customer_name, phone_num]):
            return jsonify({'error': 'Missing required fields'}), 400

        order = {
            'customer_name': customer_name,
            'phone_num': phone_num,
            'order_details': order_details
        }

        order_id = transactions_whole_to_manu.insert_transaction_to_manu(connection, order, user_id, manu_id)

        if isinstance(order_id, str):
            return jsonify({'error': order_id}), 500

        return jsonify({'message': 'Order created successfully', 'order_id': order_id}), 201
    except Exception as e:
        logger.error(f"Error in insert_transaction_whole_to_manu: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/delete_transaction_whole/<int:order_id>', methods=['DELETE'])
def delete_transaction_route_whole(order_id):
    try:
        connection = get_db()

        if not order_id:
            return jsonify({'error': 'Missing required parameter: order_id'}), 400

        message = transactions_whole_to_manu.delete_transaction(connection, order_id)
        return jsonify({'message': message}), 200
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 404
    except Exception as e:
        logger.error(f"Error in delete_transaction_route_whole: {e}")
        return jsonify({'error': 'An unexpected error occurred', 'details': str(e)}), 500

@app.route('/get_name_of_wholesaler_by_user_id', methods=['POST'])
def get_wholesaler_by_generated_id():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        connection = get_db()
        user_id = data.get('user_id')

        if not user_id:
            return jsonify({'error': 'Missing required parameter: user_id'}), 400

        user_id = transactions_whole_to_manu.get_user_id_by_user_id(connection, user_id)
        return jsonify({'user_id': user_id}), 200
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 404
    except Exception as e:
        logger.error(f"Error in get_wholesaler_by_generated_id: {e}")
        return jsonify({'error': 'An unexpected error occurred', 'details': str(e)}), 500

# Transactions retailer to wholesaler
@app.route('/get_all_transactions_for_retailer_to_wholesaler', methods=['POST'])
def get_all_transactions_route_retailer_to_wholesaler():
    try:
        connection = get_db()
        request_data = request.get_json()

        if not request_data:
            return jsonify({'error': 'Request body is required'}), 400

        user_id = request_data.get('user_id')
        if not user_id:
            return jsonify({'error': 'user_id is required'}), 400

        response_data = transactions_ret_to_whole.get_all_orders_retailer_to_wholesaler(connection, user_id)
        return jsonify(response_data), 200
    except Exception as e:
        logger.error(f"Error in get_all_transactions_route_retailer_to_wholesaler: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/get_all_transactions_for_wholesaler_to_retailer', methods=['POST'])
def get_all_transactions_route_for_wholesaler_to_retailer():
    try:
        connection = get_db()
        request_data = request.get_json()

        if not request_data:
            return jsonify({'error': 'Request body is required'}), 400

        whole_id = request_data.get('whole_id')
        if not whole_id:
            return jsonify({'error': 'whole_id is required'}), 400

        response_data = transactions_ret_to_whole.get_all_orders_whole(connection, whole_id)
        return jsonify(response_data), 200
    except Exception as e:
        logger.error(f"Error in get_all_transactions_route_for_wholesaler_to_retailer: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/insert_transaction_retailer_to_wholesaler', methods=['POST'])
def insert_transaction_retailer_to_wholesaler():
    try:
        connection = get_db()
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        logger.info(data)

        user_id = data.get('user_id')
        order_details = data.get('order_details')
        customer_name = data.get('customer_name')
        phone_num = data.get('phone_num')
        whole_id = data.get('whole_id')

        if not all([user_id, order_details, customer_name, phone_num]):
            return jsonify({'error': 'Missing required fields'}), 400

        order = {
            'customer_name': customer_name,
            'phone_num': phone_num,
            'order_details': order_details
        }

        order_id = transactions_ret_to_whole.insert_transaction_to_whole(connection, order, user_id, whole_id)

        if isinstance(order_id, str):
            return jsonify({'error': order_id}), 500

        return jsonify({'message': 'Order created successfully', 'order_id': order_id}), 201
    except Exception as e:
        logger.error(f"Error in insert_transaction_retailer_to_wholesaler: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/delete_transaction_retailer_to_wholesaler/<int:order_id>', methods=['DELETE'])
def delete_transaction_route_ret_to_whole(order_id):
    try:
        connection = get_db()

        if not order_id:
            return jsonify({'error': 'Missing required parameter: order_id'}), 400

        message = transactions_ret_to_whole.delete_transaction(connection, order_id)
        return jsonify({'message': message}), 200
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 404
    except Exception as e:
        logger.error(f"Error in delete_transaction_route_ret_to_whole: {e}")
        return jsonify({'error': 'An unexpected error occurred', 'details': str(e)}), 500

@app.route('/get_name_of_retailer_by_user_id', methods=['POST'])
def get_retailer_by_generated_id():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        connection = get_db()
        user_id = data.get('user_id')

        if not user_id:
            return jsonify({'error': 'Missing required parameter: user_id'}), 400

        user_id = transactions_ret_to_whole.get_user_id_by_user_id(connection, user_id)
        return jsonify({'user_id': user_id}), 200
    except ValueError as ve:
        return jsonify({'error': str(ve)}), 404
    except Exception as e:
        logger.error(f"Error in get_retailer_by_generated_id: {e}")
        return jsonify({'error': 'An unexpected error occurred', 'details': str(e)}), 500

# Cart wholesaler endpoints
@app.route('/add_to_cart_whole', methods=['POST'])
def add_to_cart_whole():
    try:
        connection = get_db()
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = data.get('cart_id')
        products = data.get('products')
        user_id = data.get('user_id')
        cart_list = data.get('cart_list')
        order_id = data.get('order_id')

        if not cart_id or not products:
            return jsonify({'error': 'Invalid data'}), 400

        result = cart_whole_dao.add_products_to_cart_whole(connection, cart_id, products, user_id, cart_list, order_id)

        if isinstance(result, str):
            return jsonify({'error': result}), 500

        return jsonify({'message': 'Products added to cart successfully', 'rows_affected': result}), 200
    except Exception as e:
        logger.error(f"Error in add_to_cart_whole: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/get_cart_products_whole/<int:cart_id>', methods=['POST'])
def get_cart_products_whole(cart_id):
    try:
        connection = get_db()
        request_payload = request.json

        if not request_payload or 'user_id' not in request_payload:
            return jsonify({'error': 'Missing user_id'}), 400

        user_id = request_payload['user_id']

        products = cart_whole_dao.get_cart_products_whole(connection, cart_id, user_id)

        if isinstance(products, str):
            return jsonify({'error': products}), 500

        return jsonify({'cart_id': cart_id, 'user_id': user_id, 'products': products}), 200
    except Exception as e:
        logger.error(f"Error in get_cart_products_whole: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/getCartsWhole', methods=['POST'])
def get_cart_whole():
    try:
        request_payload = request.json
        
        if not request_payload or 'user_id' not in request_payload:
            return jsonify({'error': 'user_id is required'}), 400
            
        user_id = request_payload['user_id']
        connection = get_db()
        response = cart_whole_dao.get_all_cart_whole(connection, user_id)
        return jsonify(response), 200
    except Exception as e:
        logger.error(f"Error in get_cart_whole: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/deleteCartWhole/<cart_id>', methods=['DELETE'])
def delete_cart_whole(cart_id):
    try:
        connection = get_db()
        return_id = cart_whole_dao.delete_cart_whole(connection, cart_id)
        return jsonify({'success': True, 'cart_id': return_id}), 200
    except Exception as e:
        logger.error(f"Error in delete_cart_whole: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/add_transaction_wholesaler', methods=['POST'])
def add_transaction_wholesaler():
    try:
        data = request.json
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        cart_id = data.get('cart_id')
        manu_add = data.get('manu_add')
        whole_add = data.get('whole_add')
        ret_add = data.get('ret_add')

        connection = get_db()

        if connection.is_connected():
            transactions.insert_transaction_wholesaler(connection, cart_id, manu_add, whole_add, ret_add)
            return jsonify({'message': 'Transaction added successfully!'}), 200
    except Exception as e:
        logger.error(f"Error in add_transaction_wholesaler: {e}")
        return jsonify({'error': str(e)}), 500

# Distributor dashboard
@app.route('/signup_driver', methods=['POST'])
def signup_route_driver():
    try:
        data = request.json

        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        username = data.get('username')
        password = data.get('password')
        user_type = data.get('user_type')
        driver_org = data.get('driver_org')
        distributor_id = data.get('distributor_id')

        if not all([username, password, user_type, driver_org, distributor_id]):
            return jsonify({'error': 'Missing required fields'}), 400

        connection = get_db()
        result = app_consumer_functions.sign_up_driver(connection, username, password, user_type, driver_org, distributor_id)

        if "Error" in result:
            return jsonify({'error': result}), 400
        else:
            return jsonify({'message': result}), 201
    except Exception as e:
        logger.error(f"Error in signup_route_driver: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/fetch_drivers_for_distributor', methods=['POST'])
def fetch_drivers_for_distributor():
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400
            
        driver_org_actual = data.get('driver_org_actual')

        if not driver_org_actual:
            return jsonify({'error': 'Missing required parameter: driver_org_actual'}), 400

        connection = get_db()
        cursor = connection.cursor(dictionary=True)

        query = "SELECT * FROM users_app WHERE driver_org_actual = %s"
        cursor.execute(query, (driver_org_actual,))

        users = cursor.fetchall()

        cursor.close()

        return jsonify({'users': users}), 200

    except Error as e:
        logger.error(f"Database error: {e}")
        return jsonify({'error': 'Database error occurred'}), 500
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        return jsonify({'error': 'Internal server error'}), 500

@app.route('/fetch_shipments', methods=['POST'])
def fetch_shipments():
    """Fetch shipments of a driver by driver_id."""
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        driver_id = data.get('driver_id')

        if not driver_id:
            return jsonify({'error': 'Missing required parameter: driver_id'}), 400

        connection = get_db()
        cursor = connection.cursor(dictionary=True)

        # Fetch cart_ids from transactions table
        transaction_query = "SELECT cart_id, driver_id FROM transactions WHERE driver_id = %s"
        cursor.execute(transaction_query, (driver_id,))
        transactions_result = cursor.fetchall()

        if not transactions_result:
            return jsonify({'message': 'No shipments found for the provided driver_id'}), 404

        # Extract cart_ids
        cart_ids = [transaction['cart_id'] for transaction in transactions_result]

        # Fetch shipment details from route_status
        shipment_details = []
        route_status_query = """
            SELECT cart_id, current_location, status, estimated_delivery_time, 
                   route_data, created_at, updated_at, deviation_data, current_deviation 
            FROM route_status 
            WHERE cart_id = %s
        """

        for cart_id in cart_ids:
            cursor.execute(route_status_query, (cart_id,))
            result = cursor.fetchone()
            if result:
                shipment_details.append(result)

        cursor.close()

        return jsonify({'shipments': shipment_details}), 200

    except Error as e:
        logger.error(f"Database error in fetch_shipments: {e}")
        return jsonify({'error': 'Database error occurred'}), 500
    except Exception as e:
        logger.error(f"Error in fetch_shipments: {e}")
        return jsonify({'error': 'Internal server error'}), 500
    
@app.route('/get_lats_longs', methods=['POST'])
def get_lats_longs():
    """Fetch latitude and longitude data for a given cart_id."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        cart_id = data.get('cart_id')
        if not cart_id:
            return jsonify({'error': 'Missing required parameter: cart_id'}), 400

        connection = get_db()
        result = location_setter.get_location_from_met_add(connection, cart_id)

        if result:
            return jsonify(result), 200
        else:
            return jsonify({'message': 'No location data found for the given cart_id'}), 404

    except Error as e:
        logger.error(f"MySQL error in get_lats_longs: {e}")
        return jsonify({'error': 'Database error occurred'}), 500
    except Exception as e:
        logger.error(f"Error in get_lats_longs: {e}")
        return jsonify({'error': str(e)}), 500


# ------------------------------------------------------
# Razorpay - WHOLESALE TO MANUFACTURER
# ------------------------------------------------------

@app.route('/create_razorpay_order_transactions_whole_to_manu', methods=['POST'])
def create_razorpay_order_transactions_whole_to_manu():
    """Create Razorpay order for wholesale to manufacturer transaction."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        cart_id = data.get('cart_id')
        if not cart_id:
            return jsonify({'error': 'Missing required parameter: cart_id'}), 400

        connection = get_db()
        response = transactions_whole_to_manu.razorpay_order_whole_to_manu(connection, cart_id)

        if isinstance(response, str):
            return jsonify({'error': response}), 400

        return jsonify(response), 200

    except Exception as e:
        logger.error(f"Error in create_razorpay_order_transactions_whole_to_manu: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/confirm_order_payment_transactions_whole_to_manu', methods=['POST'])
def confirm_order_payment_transactions_whole_to_manu():
    """Confirm Razorpay payment for wholesale to manufacturer transaction."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        razorpay_payment_id = data.get('razorpay_payment_id')
        razorpay_order_id = data.get('razorpay_order_id')
        razorpay_signature = data.get('razorpay_signature')
        temp_order_data = data.get('temp_order_data')

        if not all([razorpay_payment_id, razorpay_order_id, razorpay_signature, temp_order_data]):
            return jsonify({'error': 'Missing payment details'}), 400

        order_id = temp_order_data['order'][0][0]

        # Verify payment signature
        try:
            razorpay_client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature
            })
        except razorpay.errors.SignatureVerificationError:
            return jsonify({'error': 'Razorpay signature verification failed'}), 400

        connection = get_db()
        row_count = transactions_whole_to_manu.update_order_status_transactions_whole_to_manu(connection, order_id)

        if row_count == 0:
            return jsonify({'status': 'failure', 'message': 'Order ID not found'}), 404

        return jsonify({'status': 'success', 'message': f'Order ID {order_id} marked as paid'}), 200

    except Exception as e:
        logger.error(f"Error in confirm_order_payment_transactions_whole_to_manu: {e}")
        return jsonify({'error': str(e)}), 500


# ------------------------------------------------------
# Razorpay - RETAILER TO MANUFACTURER
# ------------------------------------------------------

@app.route('/create_razorpay_order_transactions_ret_to_manu', methods=['POST'])
def create_razorpay_order_transactions_ret_to_manu():
    """Create Razorpay order for retailer to manufacturer transaction."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        cart_id = data.get('cart_id')
        if not cart_id:
            return jsonify({'error': 'Missing required parameter: cart_id'}), 400

        connection = get_db()
        response = transactions_ret_to_manu.razorpay_order_ret_to_manu(connection, cart_id)

        if isinstance(response, str):
            return jsonify({'error': response}), 400

        return jsonify(response), 200

    except Exception as e:
        logger.error(f"Error in create_razorpay_order_transactions_ret_to_manu: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/confirm_order_payment_transactions_ret_to_manu', methods=['POST'])
def confirm_order_payment_transactions_ret_to_manu():
    """Confirm Razorpay payment for retailer to manufacturer transaction."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        razorpay_payment_id = data.get('razorpay_payment_id')
        razorpay_order_id = data.get('razorpay_order_id')
        razorpay_signature = data.get('razorpay_signature')
        temp_order_data = data.get('temp_order_data')

        if not all([razorpay_payment_id, razorpay_order_id, razorpay_signature, temp_order_data]):
            return jsonify({'error': 'Missing payment details'}), 400

        order_id = temp_order_data['order'][0][0]

        try:
            razorpay_client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature
            })
        except razorpay.errors.SignatureVerificationError:
            return jsonify({'error': 'Razorpay signature verification failed'}), 400

        connection = get_db()
        row_count = transactions_ret_to_manu.update_order_status_transactions_ret_to_manu(connection, order_id)

        if row_count == 0:
            return jsonify({'status': 'failure', 'message': 'Order ID not found'}), 404

        return jsonify({'status': 'success', 'message': f'Order ID {order_id} marked as paid'}), 200

    except Exception as e:
        logger.error(f"Error in confirm_order_payment_transactions_ret_to_manu: {e}")
        return jsonify({'error': str(e)}), 500


# ------------------------------------------------------
# Razorpay - RETAILER TO WHOLESALER
# ------------------------------------------------------

@app.route('/create_razorpay_order_transactions_ret_to_whole', methods=['POST'])
def create_razorpay_order_transactions_ret_to_whole():
    """Create Razorpay order for retailer to wholesaler transaction."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        cart_id = data.get('cart_id')
        if not cart_id:
            return jsonify({'error': 'Missing required parameter: cart_id'}), 400

        connection = get_db()
        response = transactions_ret_to_whole.razorpay_order_ret_to_whole(connection, cart_id)

        if isinstance(response, str):
            return jsonify({'error': response}), 400

        return jsonify(response), 200

    except Exception as e:
        logger.error(f"Error in create_razorpay_order_transactions_ret_to_whole: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/confirm_order_payment_transactions_ret_to_whole', methods=['POST'])
def confirm_order_payment_transactions_ret_to_whole():
    """Confirm Razorpay payment for retailer to wholesaler transaction."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        razorpay_payment_id = data.get('razorpay_payment_id')
        razorpay_order_id = data.get('razorpay_order_id')
        razorpay_signature = data.get('razorpay_signature')
        temp_order_data = data.get('temp_order_data')

        if not all([razorpay_payment_id, razorpay_order_id, razorpay_signature, temp_order_data]):
            return jsonify({'error': 'Missing payment details'}), 400

        order_id = temp_order_data['order'][0][0]

        try:
            razorpay_client.utility.verify_payment_signature({
                'razorpay_order_id': razorpay_order_id,
                'razorpay_payment_id': razorpay_payment_id,
                'razorpay_signature': razorpay_signature
            })
        except razorpay.errors.SignatureVerificationError:
            return jsonify({'error': 'Razorpay signature verification failed'}), 400

        connection = get_db()
        row_count = transactions_ret_to_whole.update_order_status_transactions_ret_to_whole(connection, order_id)

        if row_count == 0:
            return jsonify({'status': 'failure', 'message': 'Order ID not found'}), 404

        return jsonify({'status': 'success', 'message': f'Order ID {order_id} marked as paid'}), 200

    except Exception as e:
        logger.error(f"Error in confirm_order_payment_transactions_ret_to_whole: {e}")
        return jsonify({'error': str(e)}), 500


# ------------------------------------------------------
# GET DEVIATION DATA
# ------------------------------------------------------

@app.route('/get_deviation_data', methods=['POST'])
def get_deviation_data():
    """Fetch deviation data for a given cart_id."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Request body is required'}), 400

        cart_id = data.get('cart_id')
        if not cart_id:
            return jsonify({'error': 'Missing required parameter: cart_id'}), 400

        connection = get_db()
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT deviation_data FROM route_status WHERE cart_id = %s", (cart_id,))
        result = cursor.fetchone()

        if not result or not result.get('deviation_data'):
            return jsonify({'message': 'No deviation data found for the given cart_id'}), 404

        deviation_data = json.loads(result['deviation_data'])
        organized_data = {}

        for index, item in enumerate(deviation_data):
            organized_data[index] = {
                "start": item['start'],
                "end": deviation_data[-(index + 1)]['end']
            }

        return jsonify({'deviation_data': organized_data}), 200

    except Exception as e:
        logger.error(f"Error in get_deviation_data: {e}")
        return jsonify({'error': str(e)}), 500
    finally:
        if 'cursor' in locals():
            cursor.close()

@app.route('/api/get_all_users', methods=['GET'])
def get_all_users():
    """Fetch all users with non-null Metamask addresses."""
    try:
        connection = get_db()
        cursor = connection.cursor(dictionary=True)

        query = """
            SELECT 
                user_id, 
                generated_unique_id, 
                metamask_add 
            FROM users 
            WHERE metamask_add IS NOT NULL
        """
        cursor.execute(query)
        users = cursor.fetchall()

        if not users:
            return jsonify({
                'status': 'success',
                'message': 'No users found with Metamask addresses',
                'users': []
            }), 200

        return jsonify({
            'status': 'success',
            'count': len(users),
            'users': users
        }), 200

    except Error as e:
        logger.error(f"MySQL error in get_all_users: {e}")
        return jsonify({
            'status': 'error',
            'message': 'Database error occurred',
            'details': str(e)
        }), 500
    except Exception as e:
        logger.error(f"Unexpected error in get_all_users: {e}")
        return jsonify({
            'status': 'error',
            'message': 'Internal server error',
            'details': str(e)
        }), 500
    finally:
        if 'cursor' in locals():
            cursor.close()


if __name__ == '__main__':
    logger.info("Starting Python Flask Server...")
    app.run(
        host=Config.HOST,
        port=Config.PORT,
        debug=Config.DEBUG
    )

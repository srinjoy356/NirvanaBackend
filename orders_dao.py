import datetime
from sql_connection import get_sql_connection
import logging

logger = logging.getLogger(__name__)

def insert_order(connection, order, user_id):
    """Insert new order"""
    cursor = connection.cursor()
    try:
        order_query = """
            INSERT INTO orders_table (customer_name, total, date_time, phone_num, status, user_id)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        order_data = (
            order['customer_name'],
            0,
            datetime.datetime.now(),
            order['phone_num'],
            order['status'],
            user_id
        )
        
        cursor.execute(order_query, order_data)
        order_id = cursor.lastrowid
        logger.info(f"Created order ID: {order_id}")
        
        total_price = 0
        
        for detail in order['order_details']:
            fetch_price_query = "SELECT price_per_unit, quantity_of_uom FROM products WHERE id = %s"
            cursor.execute(fetch_price_query, (detail['product_id'],))
            result = cursor.fetchone()
            
            if result is None:
                raise ValueError(f"Product with ID {detail['product_id']} not found")
            
            price_per_unit, current_quantity = result
            
            if current_quantity < float(detail['quantity']):
                raise ValueError(f"Insufficient stock for product ID {detail['product_id']}")
            
            total_price_for_detail = float(detail['quantity']) * price_per_unit
            total_price += total_price_for_detail
            
            order_details_query = """
                INSERT INTO order_details (order_id, product_id, quantity, total_price, price_per_unit)
                VALUES (%s, %s, %s, %s, %s)
            """
            cursor.execute(order_details_query, (
                order_id,
                int(detail['product_id']),
                float(detail['quantity']),
                total_price_for_detail,
                price_per_unit
            ))
        
        update_total_query = "UPDATE orders_table SET total = %s WHERE order_id = %s"
        cursor.execute(update_total_query, (total_price, order_id))
        
        update_query = "UPDATE products SET quantity_of_uom = quantity_of_uom - %s WHERE id = %s"
        products_quantity_data = [
            (float(detail['quantity']), detail['product_id']) 
            for detail in order['order_details']
        ]
        cursor.executemany(update_query, products_quantity_data)
        
        connection.commit()
        return order_id
    except Exception as e:
        connection.rollback()
        logger.error(f"Error inserting order: {e}")
        return str(e)
    finally:
        cursor.close()

def update_order(connection, order_id, order):
    """Update existing order"""
    cursor = connection.cursor()
    try:
        update_order_query = """
            UPDATE orders_table 
            SET customer_name = %s, total = %s, date_time = %s, phone_num = %s, status = %s
            WHERE order_id = %s
        """
        
        grand_total = 0
        order_details_data = []
        
        for detail in order['order_details']:
            fetch_price_query = "SELECT price_per_unit, quantity_of_uom FROM products WHERE id = %s"
            cursor.execute(fetch_price_query, (detail['product_id'],))
            result = cursor.fetchone()
            
            if result is None:
                raise ValueError(f"Product with ID {detail['product_id']} not found")
            
            price_per_unit, current_quantity = result
            
            fetch_previous_quantity_query = """
                SELECT quantity FROM order_details 
                WHERE order_id = %s AND product_id = %s
            """
            cursor.execute(fetch_previous_quantity_query, (order_id, detail['product_id']))
            previous_quantity_result = cursor.fetchone()
            previous_quantity = float(previous_quantity_result[0]) if previous_quantity_result else 0
            
            quantity_difference = float(detail['quantity']) - previous_quantity
            
            if quantity_difference > current_quantity:
                raise ValueError(f"Insufficient stock for product ID {detail['product_id']}")
            
            total_price_for_detail = float(detail['quantity']) * price_per_unit
            grand_total += total_price_for_detail
            
            order_details_data.append((
                order_id,
                int(detail['product_id']),
                float(detail['quantity']),
                total_price_for_detail,
                price_per_unit
            ))
            
            update_products_query = """
                UPDATE products 
                SET quantity_of_uom = quantity_of_uom - %s 
                WHERE id = %s
            """
            cursor.execute(update_products_query, (quantity_difference, detail['product_id']))
        
        cursor.execute(update_order_query, (
            order['customer_name'],
            grand_total,
            datetime.datetime.now(),
            order['phone_num'],
            order['status'],
            order_id
        ))
        
        delete_order_details_query = "DELETE FROM order_details WHERE order_id = %s"
        cursor.execute(delete_order_details_query, (order_id,))
        
        insert_order_details_query = """
            INSERT INTO order_details (order_id, product_id, quantity, total_price, price_per_unit)
            VALUES (%s, %s, %s, %s, %s)
        """
        cursor.executemany(insert_order_details_query, order_details_data)
        
        connection.commit()
        return order_id
    except Exception as e:
        connection.rollback()
        logger.error(f"Error updating order: {e}")
        return str(e)
    finally:
        cursor.close()

def get_order_details(connection, order_id):
    """Get order details"""
    cursor = connection.cursor()
    query = """
        SELECT order_details.order_id, products.id, order_details.quantity,
               order_details.total_price, products.name, products.price_per_unit
        FROM order_details
        LEFT JOIN products ON order_details.product_id = products.id
        WHERE order_details.order_id = %s
    """
    
    cursor.execute(query, (order_id,))
    records = cursor.fetchall()
    
    details = []
    for row in records:
        details.append({
            'order_id': row[0],
            'product_id': row[1],
            'quantity': row[2],
            'total_price': row[3],
            'product_name': row[4],
            'price_per_unit': row[5]
        })
    
    cursor.close()
    return details

def get_all_orders(connection, user_id):
    """Get all orders for user"""
    cursor = connection.cursor()
    query = """
        SELECT order_id, customer_name, date_time, phone_num, status, total
        FROM orders_table
        WHERE user_id = %s
    """
    
    cursor.execute(query, (user_id,))
    orders = cursor.fetchall()
    
    response = []
    for order in orders:
        order_dict = {
            'order_id': order[0],
            'customer_name': order[1],
            'datetime': order[2],
            'phone_num': order[3],
            'status': order[4],
            'total': order[5],
            'order_details': get_order_details(connection, order[0])
        }
        response.append(order_dict)
    
    cursor.close()
    return response

def delete_order(connection, order_id):
    """Delete order"""
    cursor = connection.cursor()
    try:
        delete_order_details_query = "DELETE FROM order_details WHERE order_id = %s"
        cursor.execute(delete_order_details_query, (order_id,))
        
        delete_order_query = "DELETE FROM orders_table WHERE order_id = %s"
        cursor.execute(delete_order_query, (order_id,))
        
        connection.commit()
        return f"Order with ID {order_id} deleted successfully"
    except Exception as e:
        connection.rollback()
        logger.error(f"Error deleting order: {e}")
        return str(e)
    finally:
        cursor.close()

if __name__ == '__main__':
    connection = get_sql_connection()
    print(get_all_orders(connection, 1))

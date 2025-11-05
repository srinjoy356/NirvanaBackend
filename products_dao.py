from sql_connection import get_sql_connection
from datetime import date
import json
import logging

logger = logging.getLogger(__name__)

def get_all_products(connection, user_id):
    """Get all products for a user"""
    cursor = connection.cursor()
    query = """
        SELECT products.id, products.name, products.price_per_unit, uom_table.uom_name,
               products.quantity_of_uom, products.category, products.exp_date,
               products.shelf_num, products.picture_of_the_prod, products.description, 
               products.reference_cart
        FROM products
        INNER JOIN uom_table ON products.uom_id = uom_table.uom_id
        WHERE products.user_id = %s
    """
    
    cursor.execute(query, (user_id,))
    response = []
    
    for (id, name, price_per_unit, uom_name, quantity_of_uom, category, exp_date, 
         shelf_num, picture_of_the_prod, description, reference_cart) in cursor:
        try:
            parsed_reference_cart = json.loads(reference_cart) if reference_cart else {}
        except json.JSONDecodeError:
            parsed_reference_cart = {}
        
        response.append({
            'product_id': id,
            'name': name,
            'price_per_unit': price_per_unit,
            'uom_name': uom_name,
            'quantity_of_uom': quantity_of_uom,
            'category': category,
            'exp_date': exp_date,
            'shelf_num': shelf_num,
            'picture_of_the_prod': picture_of_the_prod,
            'description': description,
            'reference_cart': parsed_reference_cart
        })
    
    cursor.close()
    return response

def insert_new_product(connection, product, user_id, cart_id=None):
    """Insert new product"""
    cursor = connection.cursor()
    
    if cart_id:
        reference_cart = {
            "0": {
                "cart_id": cart_id,
                "quantity": product.get('cart_quantity', product.get('quantity_of_uom', 0)),
                "exp_date": product['exp_date'].isoformat() if product.get('exp_date') else None
            }
        }
    else:
        reference_cart = product.get('reference_cart', {})
        if isinstance(reference_cart, str):
            try:
                reference_cart = json.loads(reference_cart)
            except json.JSONDecodeError:
                reference_cart = {}
    
    query = """
        INSERT INTO products 
        (name, uom_id, price_per_unit, quantity_of_uom, category, exp_date, 
         shelf_num, picture_of_the_prod, description, user_id, reference_cart)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    
    data = (
        product['name'],
        product.get('uom_id'),
        product.get('price_per_unit'),
        product.get('quantity_of_uom', 0),
        product.get('category'),
        product.get('exp_date'),
        product.get('shelf_num'),
        product.get('picture_of_the_prod'),
        product.get('description'),
        user_id,
        json.dumps(reference_cart) if reference_cart else None
    )
    
    cursor.execute(query, data)
    connection.commit()
    
    product_id = cursor.lastrowid
    cursor.close()
    return product_id

def delete_product(connection, product_id):
    """Delete product"""
    cursor = connection.cursor()
    query = "DELETE FROM products WHERE id = %s"
    cursor.execute(query, (product_id,))
    connection.commit()
    cursor.close()
    return product_id

def edit_product(connection, product_id, updated_product):
    """Edit product"""
    cursor = connection.cursor()
    query = """
        UPDATE products 
        SET name = %s, price_per_unit = %s, quantity_of_uom = %s, category = %s,
            shelf_num = %s, picture_of_the_prod = %s, description = %s, exp_date = %s
        WHERE id = %s
    """
    
    data = (
        updated_product['name'],
        updated_product['price_per_unit'],
        updated_product['quantity_of_uom'],
        updated_product['category'],
        updated_product['shelf_num'],
        updated_product['picture_of_the_prod'],
        updated_product['description'],
        updated_product['expiry_date'],
        product_id
    )
    
    cursor.execute(query, data)
    connection.commit()
    
    rows_affected = cursor.rowcount
    cursor.close()
    return rows_affected

def add_cart_products(connection, cart_id, user_id):
    """Add cart products to inventory"""
    cursor = connection.cursor()
    
    query = """
        SELECT p.name, p.uom_id, p.price_per_unit, p.quantity_of_uom, p.category,
               p.exp_date, p.shelf_num, p.picture_of_the_prod, p.description, c.quantity
        FROM cart_manu c
        JOIN products_manu p ON c.product_id = p.id
        WHERE c.cart_id = %s
    """
    
    logger.info(f"Fetching products from cart_id: {cart_id}")
    cursor.execute(query, (cart_id,))
    products_in_cart = cursor.fetchall()
    logger.info(f"Products in cart: {products_in_cart}")
    
    inserted_or_updated_product_ids = []
    
    for product in products_in_cart:
        product_data = {
            'name': product[0],
            'uom_id': product[1],
            'price_per_unit': product[2],
            'quantity_of_uom': product[3],
            'category': product[4],
            'exp_date': product[5],
            'shelf_num': product[6],
            'picture_of_the_prod': product[7],
            'description': product[8],
            'quantity': product[9]
        }
        
        check_query = """
            SELECT id, quantity_of_uom, reference_cart 
            FROM products 
            WHERE name = %s AND user_id = %s
        """
        cursor.execute(check_query, (product_data['name'], user_id))
        existing_product = cursor.fetchone()
        
        if existing_product:
            product_id = existing_product[0]
            existing_quantity = existing_product[1]
            existing_reference_cart = existing_product[2] or "{}"
            
            try:
                cart_references = json.loads(existing_reference_cart)
            except json.JSONDecodeError:
                cart_references = {}
                logger.error("Error decoding reference_cart, starting with empty dictionary.")
            
            cart_id_exists = any(
                ref.get('cart_id') == cart_id 
                for ref in cart_references.values()
            )
            
            if cart_id_exists:
                logger.info(f"Cart ID {cart_id} already exists in reference_cart for product {product_data['name']}")
                continue
            
            next_index = str(len(cart_references))
            cart_references[next_index] = {
                "cart_id": cart_id,
                "quantity": product_data['quantity'],
                "exp_date": product_data['exp_date'].isoformat() if product_data['exp_date'] else None
            }
            
            new_quantity = existing_quantity + product_data['quantity']
            
            update_query = """
                UPDATE products 
                SET quantity_of_uom = %s, reference_cart = %s 
                WHERE id = %s
            """
            cursor.execute(update_query, (new_quantity, json.dumps(cart_references), product_id))
            logger.info(f"Updated product {product_data['name']} successfully.")
            inserted_or_updated_product_ids.append(product_id)
        else:
            initial_reference_cart = {
                "0": {
                    "cart_id": cart_id,
                    "quantity": product_data['quantity'],
                    "exp_date": product_data['exp_date'].isoformat() if product_data['exp_date'] else None
                }
            }
            product_data['reference_cart'] = json.dumps(initial_reference_cart)
            
            logger.info(f"Inserting new product {product_data['name']}")
            new_product_id = insert_new_product(connection, product_data, user_id)
            logger.info(f"Inserted new product {product_data['name']} with ID {new_product_id}")
            inserted_or_updated_product_ids.append(new_product_id)
    
    connection.commit()
    logger.info(f"All products processed. Inserted/Updated product IDs: {inserted_or_updated_product_ids}")
    cursor.close()
    return inserted_or_updated_product_ids

def add_cart_products_whole(connection, cart_id, user_id):
    """Add cart products from wholesaler"""
    cursor = connection.cursor()
    
    query = "SELECT products, products_added FROM cart_whole WHERE cart_id = %s"
    cursor.execute(query, (cart_id,))
    cart_data = cursor.fetchone()
    
    if cart_data and cart_data[1] == 0:
        products_in_cart = json.loads(cart_data[0])
        inserted_or_updated_product_ids = []
        
        for product_key, product_value in products_in_cart.items():
            product_data = {
                'product_id': product_value['product_id'],
                'quantity': product_value['quantity']
            }
            
            product_query = """
                SELECT name, uom_id, price_per_unit, quantity_of_uom, category,
                       exp_date, shelf_num, picture_of_the_prod, description
                FROM products_whole
                WHERE id = %s
            """
            cursor.execute(product_query, (product_data['product_id'],))
            product = cursor.fetchone()
            
            if product:
                product_data.update({
                    'name': product[0],
                    'uom_id': product[1],
                    'price_per_unit': product[2],
                    'quantity_of_uom': product[3],
                    'category': product[4],
                    'exp_date': product[5],
                    'shelf_num': product[6],
                    'picture_of_the_prod': product[7],
                    'description': product[8]
                })
                
                check_query = """
                    SELECT id, quantity_of_uom 
                    FROM products 
                    WHERE name = %s AND user_id = %s
                """
                cursor.execute(check_query, (product_data['name'], user_id))
                existing_product = cursor.fetchone()
                
                if existing_product:
                    product_id = existing_product[0]
                    existing_quantity = existing_product[1]
                    new_quantity = existing_quantity + product_data['quantity']
                    
                    update_query = "UPDATE products SET quantity_of_uom = %s WHERE id = %s"
                    cursor.execute(update_query, (new_quantity, product_id))
                    logger.info(f"Updated product {product_data['name']} with new quantity {new_quantity}")
                    inserted_or_updated_product_ids.append(product_id)
                else:
                    new_product_id = insert_new_product(connection, product_data, user_id)
                    logger.info(f"Inserted new product {product_data['name']} with ID {new_product_id}")
                    inserted_or_updated_product_ids.append(new_product_id)
        
        update_cart_query = "UPDATE cart_whole SET products_added = 1 WHERE cart_id = %s"
        cursor.execute(update_cart_query, (cart_id,))
        
        connection.commit()
        cursor.close()
        return inserted_or_updated_product_ids
    
    cursor.close()
    return []

if __name__ == '__main__':
    connection = get_sql_connection()
    print(get_all_products(connection, 1))

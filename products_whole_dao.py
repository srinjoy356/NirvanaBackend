from sql_connection import get_sql_connection
from datetime import date
import json

def get_all_products_whole(connection, user_id):
    """Get all wholesaler products"""
    cursor = connection.cursor()
    query = """
        SELECT products_whole.id, products_whole.name, products_whole.price_per_unit,
               uom_table.uom_name, products_whole.quantity_of_uom, products_whole.category,
               products_whole.exp_date, products_whole.shelf_num, products_whole.description,
               products_whole.reference_cart
        FROM products_whole
        INNER JOIN uom_table ON products_whole.uom_id = uom_table.uom_id
        WHERE products_whole.user_id = %s
    """
    
    cursor.execute(query, (user_id,))
    response = []
    
    for (id, name, price_per_unit, uom_name, quantity_of_uom, category, 
         exp_date, shelf_num, description, reference_cart) in cursor:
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
            'description': description,
            'reference_cart': parsed_reference_cart
        })
    
    cursor.close()
    return response

def insert_new_product_whole(connection, product, user_id):
    """Insert new wholesaler product"""
    cursor = connection.cursor()
    
    reference_cart = product.get('reference_cart', {})
    if isinstance(reference_cart, str):
        try:
            reference_cart = json.loads(reference_cart)
        except json.JSONDecodeError:
            reference_cart = {}
    
    query = """
        INSERT INTO products_whole 
        (name, uom_id, price_per_unit, quantity_of_uom, category, exp_date, 
         shelf_num, description, user_id, reference_cart)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    
    data = (
        product['name'],
        product.get('uom_id'),
        product.get('price_per_unit'),
        product.get('quantity_of_uom', 0),
        product.get('category'),
        product.get('exp_date'),
        product.get('shelf_num'),
        product.get('description'),
        user_id,
        json.dumps(reference_cart) if reference_cart else None
    )
    
    cursor.execute(query, data)
    connection.commit()
    
    product_id = cursor.lastrowid
    cursor.close()
    return product_id

def delete_product_whole(connection, product_id):
    """Delete wholesaler product"""
    cursor = connection.cursor()
    query = "DELETE FROM products_whole WHERE id = %s"
    cursor.execute(query, (product_id,))
    connection.commit()
    cursor.close()
    return product_id

def edit_product_whole(connection, product_id, updated_product):
    """Edit wholesaler product"""
    cursor = connection.cursor()
    query = """
        UPDATE products_whole 
        SET name = %s, price_per_unit = %s, quantity_of_uom = %s, category = %s,
            shelf_num = %s, description = %s, exp_date = %s
        WHERE id = %s
    """
    
    data = (
        updated_product['name'],
        updated_product['price_per_unit'],
        updated_product['quantity_of_uom'],
        updated_product['category'],
        updated_product['shelf_num'],
        updated_product['description'],
        updated_product['expiry_date'],
        product_id
    )
    
    cursor.execute(query, data)
    connection.commit()
    
    rows_affected = cursor.rowcount
    cursor.close()
    return rows_affected

if __name__ == '__main__':
    connection = get_sql_connection()
    print(get_all_products_whole(connection, 1))

from sql_connection import get_sql_connection
from datetime import date

def get_all_products_manu(connection, user_id):
    """Get all manufacturer products"""
    cursor = connection.cursor()
    query = """
        SELECT products_manu.id, products_manu.name, products_manu.price_per_unit,
               uom_table.uom_name, products_manu.quantity_of_uom, products_manu.category,
               products_manu.exp_date, products_manu.shelf_num, products_manu.description
        FROM products_manu
        INNER JOIN uom_table ON products_manu.uom_id = uom_table.uom_id
        WHERE products_manu.user_id = %s
    """
    
    cursor.execute(query, (user_id,))
    response = []
    
    for (id, name, price_per_unit, uom_name, quantity_of_uom, category, 
         exp_date, shelf_num, description) in cursor:
        response.append({
            'product_id': id,
            'name': name,
            'price_per_unit': price_per_unit,
            'uom_name': uom_name,
            'quantity_of_uom': quantity_of_uom,
            'category': category,
            'exp_date': exp_date,
            'shelf_num': shelf_num,
            'description': description
        })
    
    cursor.close()
    return response

def insert_new_product_manu(connection, product, user_id):
    """Insert new manufacturer product"""
    cursor = connection.cursor()
    query = """
        INSERT INTO products_manu 
        (name, uom_id, price_per_unit, quantity_of_uom, category, exp_date, 
         shelf_num, description, user_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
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
        user_id
    )
    
    cursor.execute(query, data)
    connection.commit()
    
    product_id = cursor.lastrowid
    cursor.close()
    return product_id

def delete_product_manu(connection, product_id):
    """Delete manufacturer product"""
    cursor = connection.cursor()
    query = "DELETE FROM products_manu WHERE id = %s"
    cursor.execute(query, (product_id,))
    connection.commit()
    cursor.close()
    return product_id

def edit_product_manu(connection, product_id, updated_product):
    """Edit manufacturer product"""
    cursor = connection.cursor()
    query = """
        UPDATE products_manu 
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
    print(get_all_products_manu(connection, 1))

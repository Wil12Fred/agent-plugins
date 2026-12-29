const db = require('../db');

async function findOrderWithItems(id) {
  const sql = `
    SELECT o.*, i.sku
    FROM orders o
    JOIN order_items i ON i.order_id = o.id
    WHERE o.id = $1`;
  return db.raw(sql, [id]);
}

async function insertOrder(userId, items) {
  const [order] = await db('orders').insert({ user_id: userId }).returning('*');
  await db.into('order_items').insert(items.map((item) => ({ ...item, order_id: order.id })));
  const month = new Date().getMonth();
  await db.raw(`INSERT INTO order_archive_${month} SELECT * FROM orders WHERE id = ?`, [order.id]);
  return order;
}

module.exports = { findOrderWithItems, insertOrder };

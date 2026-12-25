const axios = require('axios');
const got = require('got');
const { emailQueue, redis } = require('../queues');
const repo = require('../repo/orders');

const payments = axios.create({ baseURL: 'https://payments.example.com/v1' });

async function getOrder(req, res) {
  const order = await loadOrder(req.params.id, req.query.expand);
  res.json(order);
}

async function loadOrder(id, expand) {
  const order = await repo.findOrderWithItems(id);
  if (expand) {
    order.shipping = await fetch(`${process.env.SHIPPING_URL}/tracking/${order.id}`);
  }
  return order;
}

async function createOrder(req, res) {
  const { userId, items } = req.body;
  const order = await repo.insertOrder(userId, items);
  await redis.lpush('orders:new', JSON.stringify(order));
  await emailQueue.add('order-created', { orderId: order.id });
  await payments.post('/charges', { amount: order.total });
  await axios.post('https://ledger.example.net/entries', { order: order.id });
  await got(process.env.HOOK_URL);
  await notifyWarehouse(order);
  res.status(201).json(order);
}

module.exports = { getOrder, createOrder };

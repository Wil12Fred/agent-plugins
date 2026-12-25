const { Router } = require('express');
const orders = require('../services/orders');
const db = require('../db');

const router = Router();

function auth(req, res, next) {
  next();
}

router.get('/:id', orders.getOrder);
router.post('/', auth, orders.createOrder);
router.delete('/:id', async (req, res) => {
  await db('orders').where({ id: req.params.id }).del();
  res.status(204).end();
});
router.get(`/${process.env.EXTRA}`, orders.getOrder);

module.exports = router;

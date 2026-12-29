const express = require('express');
const { User, Address } = require('../models');
const bcrypt = require('bcrypt');

const router = express.Router();

async function getUser(req, res) {
  const user = await User.findByPk(req.params.userId);
  const addresses = await Address.findAll({ where: { userId: user.id } });
  res.json({ user, addresses });
}

async function updateUser(req, res) {
  const { email, password } = req.body;
  const hash = await bcrypt.hash(password, 10);
  await User.update({ email, hash }, { where: { id: req.params.userId } });
  res.status(204).end();
}

router.get('/:userId', getUser);
router.put('/:userId', updateUser);

module.exports = router;

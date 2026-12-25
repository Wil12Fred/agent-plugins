const { Router } = require('express');
const db = require('../db');

const router = Router();

router.get('/stats', async (req, res) => {
  const table = req.query.table;
  const rows = await db(table).count();
  const legacy = await db.raw('SELECT count(*) FROM ' + table);
  res.json({ rows, legacy });
});

module.exports = router;

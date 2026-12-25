// An invented shop, written to exercise codemap. It is never run.
const express = require('express');
const ordersRouter = require('./routes/orders');
const usersRouter = require('./routes/users');

const app = express();
app.use(express.json());
app.use('/api/orders', ordersRouter);
app.use('/api/users', usersRouter);
// The admin prefix comes from the environment: codemap cannot know it.
app.use(process.env.ADMIN_PREFIX, require('./routes/admin'));

/* app.get('/commented-out', (req, res) => res.send('never a route')); */
app.get('/health', (req, res) => {
  res.json({ ok: true, note: "app.get('/inside-a-string') is not a route" });
});

module.exports = app;

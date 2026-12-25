const { Worker } = require('bullmq');
const { redis } = require('./queues');

new Worker('emails', async (job) => job.data);

async function drain() {
  const next = await redis.brpop('orders:new', 0);
  await redis.subscribe('stock-events');
  return next;
}

module.exports = { drain };

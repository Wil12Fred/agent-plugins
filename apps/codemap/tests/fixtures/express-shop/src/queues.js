const { Queue } = require('bullmq');
const Redis = require('ioredis');

const emailQueue = new Queue('emails');
const redis = new Redis();
const name = process.env.QUEUE_NAME;
const dynamicQueue = new Queue(name);

module.exports = { emailQueue, redis, dynamicQueue };

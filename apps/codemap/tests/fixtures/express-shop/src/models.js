const { Sequelize, DataTypes } = require('sequelize');

const sequelize = new Sequelize(process.env.DATABASE_URL);
const User = sequelize.define('User', { email: DataTypes.STRING }, { tableName: 'users' });
const Address = sequelize.define('addresses', { line: DataTypes.STRING });

module.exports = { User, Address };

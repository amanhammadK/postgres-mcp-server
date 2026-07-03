import pkg from "pg";
const { Pool } = pkg;

let pool;

/**
 * Initializes the Postgres connection pool
 * @param {Object} [config] Custom config, normally uses PG* env vars
 */
export function initPool(config) {
    pool = new Pool(config);
}

/**
 * Executes a query
 * @param {string} text
 * @param {Array} params
 * @returns {Promise<Object>}
 */
export async function executeQuery(text, params = []) {
    if (!pool) {
        throw new Error("Database pool not initialized");
    }
    const client = await pool.connect();
    try {
        const result = await client.query(text, params);
        return result.rows;
    } finally {
        client.release();
    }
}

/**
 * Closes the pool
 */
export async function closePool() {
    if (pool) {
        await pool.end();
        pool = null;
    }
}

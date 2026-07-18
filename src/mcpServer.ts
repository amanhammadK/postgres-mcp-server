import{Server}from"@modelcontextprotocol/sdk/server/index.js";import{z}from"zod";import{query,listTables,describeTable,getSchema,testConnection}from"./tools/db.js";
const s=new Server({name:"postgres-mcp-server",version:"1.0.0"},{capabilities:{tools:{}}});
s.setRequestHandler("tools/list",async()=>({tools:[
{name:"query",description:"Execute a SQL query",inputSchema:{type:"object",properties:{sql:{type:"string"},params:{type:"array",items:{type:"string"}}},required:["sql"]}},
{name:"list_tables",description:"List database tables",inputSchema:{type:"object",properties:{schema:{type:"string"}}}},
{name:"describe_table",description:"Describe table columns",inputSchema:{type:"object",properties:{table:{type:"string"},schema:{type:"string"}},required:["table"]}},
{name:"get_schema",description:"Get full database schema",inputSchema:{type:"object",properties:{schema:{type:"string"}}}},
{name:"test_connection",description:"Test database connection",inputSchema:{type:"object",properties:{}}},
]}));
s.setRequestHandler("tools/call",async(req)=>{const{name:n,arguments:a}=req.params;
if(n==="query"){const{p}=z.object({sql:z.string(),params:z.array(z.string()).optional()}).parse(a);return{content:[{type:"text",text:JSON.stringify(await query(p.sql,p.params||[]))}]}}
if(n==="list_tables"){const{p}=z.object({schema:z.string().optional()}).parse(a);return{content:[{type:"text",text:JSON.stringify(await listTables(p.schema))}]}}
if(n==="describe_table"){const{p}=z.object({table:z.string(),schema:z.string().optional()}).parse(a);return{content:[{type:"text",text:JSON.stringify(await describeTable(p.table,p.schema))}]}}
if(n==="get_schema"){const{p}=z.object({schema:z.string().optional()}).parse(a);return{content:[{type:"text",text:JSON.stringify(await getSchema(p.schema))}]}}
if(n==="test_connection"){const r=await testConnection();return{content:[{type:"text",text:JSON.stringify(r)}]}}
throw Error("Unknown tool")});export{server};
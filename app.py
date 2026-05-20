import streamlit as st
from dotenv import load_dotenv
import pyodbc
import os
import re
from openai import AzureOpenAI


# 
# LOAD ENV
# 

load_dotenv()

endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
model_name = "gpt-5.4-mini"
deployment = "gpt-5.4-mini"

subscription_key =  os.getenv("AZURE_OPENAI_KEY")
api_version = "2024-12-01-preview"

client = AzureOpenAI(
    api_version=api_version,
    azure_endpoint=endpoint,
    api_key=subscription_key,
)

# 
# SQL SERVER CONNECTION
# 

conn = pyodbc.connect(
    f"""
    DRIVER={{ODBC Driver 17 for SQL Server}};
    SERVER={os.getenv("DB_SERVER")};
    DATABASE={os.getenv("DB_NAME")};
    UID={os.getenv("DB_USER")};
    PWD={os.getenv("DB_PASSWORD")};
    """
)

cursor = conn.cursor()

# 
# STREAMLIT PAGE
# 

st.set_page_config(
    page_title="AI Intelligent App",
    page_icon="🧠",
    layout="wide"
)

st.title("🧠 AI Intelligent App")
st.write("Ask questions about your SQL Server database.")

# 
# CHAT MEMORY
# 

if "messages" not in st.session_state:
    st.session_state.messages = []

# 
# SHOW OLD MESSAGES
# 

for message in st.session_state.messages:

    with st.chat_message(message["role"]):
        st.markdown(message["content"])

# 
# GET DATABASE SCHEMA
# 

@st.cache_data
def get_database_schema():

    schema_query = """
    SELECT
        TABLE_NAME,
        COLUMN_NAME,
        DATA_TYPE
    FROM INFORMATION_SCHEMA.COLUMNS
    ORDER BY TABLE_NAME, ORDINAL_POSITION
    """

    cursor.execute(schema_query)

    rows = cursor.fetchall()

    schema = {}

    for table, column, datatype in rows:

        if table not in schema:
            schema[table] = []

        schema[table].append(f"{column} ({datatype})")

    return schema
    # schema_text = ""

    # for table, columns in schema.items():

    #     schema_text += f"\nTable: {table}\n"
    #     schema_text += "Columns:\n"

    #     for col in columns:
    #         schema_text += f" - {col}\n"

    # return schema_text

# 
# GET FOREIGN KEY RELATIONSHIPS
# 

@st.cache_data
def get_relationships():

    relationship_query = """
    SELECT
        FK.TABLE_NAME AS FK_TABLE,
        CU.COLUMN_NAME AS FK_COLUMN,
        PK.TABLE_NAME AS PK_TABLE,
        PT.COLUMN_NAME AS PK_COLUMN
    FROM INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS C
    INNER JOIN INFORMATION_SCHEMA.TABLE_CONSTRAINTS FK
        ON C.CONSTRAINT_NAME = FK.CONSTRAINT_NAME
    INNER JOIN INFORMATION_SCHEMA.TABLE_CONSTRAINTS PK
        ON C.UNIQUE_CONSTRAINT_NAME = PK.CONSTRAINT_NAME
    INNER JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE CU
        ON C.CONSTRAINT_NAME = CU.CONSTRAINT_NAME
    INNER JOIN (
        SELECT
            i1.TABLE_NAME,
            i2.COLUMN_NAME
        FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS i1
        INNER JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE i2
            ON i1.CONSTRAINT_NAME = i2.CONSTRAINT_NAME
        WHERE i1.CONSTRAINT_TYPE = 'PRIMARY KEY'
    ) PT
        ON PT.TABLE_NAME = PK.TABLE_NAME
    """

    try:

        cursor.execute(relationship_query)

        rows = cursor.fetchall()

        relationship_text = ""

        for row in rows:

            relationship_text += (
                f"- {row.FK_TABLE}.{row.FK_COLUMN} "
                f"-> {row.PK_TABLE}.{row.PK_COLUMN}\n"
            )

        return relationship_text

    except:
        return "No relationships found."
    

def get_relevant_schema(user_input, full_schema):

    relevant_schema = ""

    keywords = user_input.lower().split()

    matched_tables = []

    for table in full_schema.keys():

        table_lower = table.lower()

        # Match table names with user words
        if any(keyword in table_lower for keyword in keywords):

            matched_tables.append(table)

    # Fallback if nothing matched
    if len(matched_tables) == 0:

        matched_tables = list(full_schema.keys())[:5]

    # Limit tables
    matched_tables = matched_tables[:10]

    for table in matched_tables:

        relevant_schema += f"\nTable: {table}\n"
        relevant_schema += "Columns:\n"

        # Limit columns
        for col in full_schema[table][:20]:

            relevant_schema += f" - {col}\n"

    return relevant_schema

# 
# LOAD SCHEMA + RELATIONSHIPS
# 

# schema_info = get_database_schema()
# relationship_info = get_relationships()

# schema_info = get_database_schema()

# # Limit schema size
# schema_info = schema_info[:50000]

# relationship_info = get_relationships()

# # Limit relationships size
# relationship_info = relationship_info[:10000]


full_schema = get_database_schema()

relationship_info = get_relationships()

# 
# SAFE SQL VALIDATION
# 

def fix_sql_query(original_query, error_message, user_input):

    fix_prompt = f"""
You generated an SQL query that failed.

USER REQUEST:
{user_input}

FAILED SQL:
{original_query}

DATABASE ERROR:
{error_message}

IMPORTANT:
- Fix the SQL query
- Use SQL Server syntax
- Return ONLY SQL query
- Only SELECT queries allowed
- Use correct table and column names from schema
"""

    response = client.chat.completions.create(

        # model="openai/gpt-4.1",
        model = deployment,

        messages=[

            {
                "role": "system",
                "content": system_prompt
            },

            {
                "role": "user",
                "content": fix_prompt
            }

        ],

        # temperature=0,
        # max_tokens=300
        max_completion_tokens=16384
    )

    fixed_sql = response.choices[0].message.content.strip()

    fixed_sql = fixed_sql.replace("```sql", "")
    fixed_sql = fixed_sql.replace("```", "")
    fixed_sql = fixed_sql.strip()

    return fixed_sql

def validate_sql(query):

    forbidden_keywords = [
        "DELETE",
        "DROP",
        "UPDATE",
        "INSERT",
        "ALTER",
        "TRUNCATE",
        "EXEC",
        "MERGE",
        "CREATE"
    ]

    upper_query = query.upper()

    for keyword in forbidden_keywords:

        if re.search(rf"\b{keyword}\b", upper_query):
            return False

    return upper_query.strip().startswith("SELECT")

# 
# RUN SQL QUERY
# 

def run_sql_query(query):

    if not validate_sql(query):

        return "❌ Unsafe query detected. Only SELECT queries are allowed."

    try:

        cursor.execute(query)

        columns = [column[0] for column in cursor.description]

        rows = cursor.fetchall()

        results = []

        for row in rows:

            results.append(dict(zip(columns, row)))

        return results

    except Exception as e:

        return f"❌ Database Error: {str(e)}"

# 
# USER INPUT
# 

user_input = st.chat_input("Ask about your database...")

# 
# MAIN LOGIC
# 
if user_input:
    
    schema_info = get_relevant_schema(
        user_input,
        full_schema
    )

else:
    
    schema_info = ""
    
    
assistant_message = ""

if user_input:

    # Save user message
    st.session_state.messages.append({
        "role": "user",
        "content": user_input
    })

    # Show user message
    with st.chat_message("user"):
        st.markdown(user_input)

    # Assistant message
    with st.chat_message("assistant"):

        with st.spinner("Generating SQL query..."):

            try:

                # 
                # SYSTEM PROMPT
                # 

                system_prompt = f"""
                You are an expert SQL Server assistant.

                DATABASE SCHEMA:
                {schema_info}

                DATABASE RELATIONSHIPS:
                {relationship_info}

                RULES:
                - Convert user questions into SQL queries
                - Return ONLY SQL query
                - Use SQL Server syntax
                - Only generate SELECT queries
                - Never generate DELETE, DROP, UPDATE, INSERT, ALTER, TRUNCATE
                - Use exact table names and column names from schema
                - Use JOINs where appropriate
                - Use TOP instead of LIMIT
                - Prefer readable SQL formatting
                - If user asks vague questions, infer best matching columns

                EXAMPLES:

                User: show all tables
                SQL:
                SELECT TABLE_NAME
                FROM INFORMATION_SCHEMA.TABLES;

                User: show top 10 customers
                SQL:
                SELECT TOP 10 *
                FROM CUSTTABLE;

                User: total sales by customer
                SQL:
                SELECT
                    c.ACCOUNTNUM,
                    c.NAME,
                    SUM(s.LINEAMOUNT) AS TotalSales
                FROM SALESLINE s
                JOIN CUSTTABLE c
                    ON s.CUSTACCOUNT = c.ACCOUNTNUM
                GROUP BY
                    c.ACCOUNTNUM,
                    c.NAME;
                """

                # 
                # GENERATE SQL
                # 

                response = client.chat.completions.create(

                    # model="openai/gpt-4.1",
                    model=deployment,

                    messages=[

                        {
                            "role": "system",
                            "content": system_prompt
                        },

                        {
                            "role": "user",
                            "content": f"""
                            Generate SQL query for this request:

                            {user_input}

                            Return ONLY SQL query.
                            """
                        }

                    ],

                    temperature=0,
                    # max_tokens=200
                    max_completion_tokens=16384

                )

                # 
                # EXTRACT SQL
                # 

                sql_query = response.choices[0].message.content.strip()

                sql_query = sql_query.replace("```sql", "")
                sql_query = sql_query.replace("```", "")
                sql_query = sql_query.strip()

                # 
                # VALIDATE SQL
                # 

                if not validate_sql(sql_query):

                    raise Exception(
                        "Unsafe SQL generated. Query blocked."
                    )

                # 
                # EXECUTE SQL
                # 

                # results = run_sql_query(sql_query)
                results = run_sql_query(sql_query)

                # Auto-fix SQL if error occurs
                if isinstance(results, str) and "Database Error" in results:

                    fixed_sql = fix_sql_query(
                        sql_query,
                        results,
                        user_input
                    )

                    # Run fixed query
                    fixed_results = run_sql_query(fixed_sql)

                    # If fixed successfully
                    if not (
                        isinstance(fixed_results, str)
                        and "Database Error" in fixed_results
                    ):

                        sql_query = fixed_sql
                        results = fixed_results

                # 
                # SHOW SQL
                # 

                st.subheader("Generated SQL Query")

                st.code(sql_query, language="sql")

                # 
                # SHOW RESULTS
                # 

                st.subheader("Database Results")

                if isinstance(results, list):

                    if len(results) > 0:

                        st.dataframe(results, use_container_width=True)

                    else:

                        st.info("No data found.")

                else:
                    st.error(results)

            # 
            # SAVE MESSAGE
            # 
                assistant_message = f"""
                Generated SQL Query:

                {sql_query}

                Results:

                {results}
                """

            except Exception as e:

                assistant_message = f"❌ Error: {str(e)}"

                st.error(assistant_message)

            # Save assistant response

            if assistant_message:

                st.session_state.messages.append({
                    "role": "assistant",
                    "content": assistant_message
                })
    
# Sidebar
with st.sidebar:

    st.header("Example Questions")

    st.markdown("""
                - Show all tables
                - Show top 10 customers
                - Show all vendors
                - Count total customers
                - Show recent sales orders
                """)

    # Clear chat
    if st.button("🗑 Clear Chat"):

        st.session_state.messages = []

        st.rerun()
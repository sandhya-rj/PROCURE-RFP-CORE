🧱 SYSTEM OVERVIEW
User Query
   ↓
Playwright Scraper (Persistent Chrome)
   ↓
SAM.gov Navigation
   ↓
Search Execution
   ↓
Result Extraction
   ↓
Detail Page Extraction
   ↓
Parser / Normalizer
   ↓
Postgres DB
   ↓
Verification Layer
🧠 COMPONENTS
1. Playwright Layer
Persistent browser session

Uses real Chrome profile

Avoids bot detection

Executes navigation + search

2. Scraper Layer
Responsible for:

search execution

result detection

link extraction

pagination (future)

3. Parser Layer
Responsible for:

cleaning text

formatting dates

validating fields

rejecting invalid records

4. Database Layer
PostgreSQL

strict schema

unique constraint on opportunity_id

5. Verification Layer
Ensures:

no fake data

no null critical fields

source integrity

🧱 DATABASE SCHEMA
opportunities
-------------
id (uuid)
opportunity_id (unique)
title
agency
posted_date
response_deadline
source ("sam.gov")
source_url (NOT NULL)
created_at
🔄 DATA FLOW RULE
At NO POINT should data be:

generated

inferred

patched

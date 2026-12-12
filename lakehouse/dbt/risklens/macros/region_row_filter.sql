-- Row level security by region. A user sees only the regions listed for them in
-- risklens.security.region_access ('*' means all). The first run lists the person
-- running dbt with '*', so a new environment is not left empty.

{% macro region_filter_setup_schema() %}
  create schema if not exists risklens.security
{% endmacro %}

{% macro region_filter_setup_table() %}
  create table if not exists risklens.security.region_access (user_name string, region string)
{% endmacro %}

{% macro region_filter_setup_default() %}
  insert into risklens.security.region_access
  select current_user(), '*'
  where not exists (select 1 from risklens.security.region_access)
{% endmacro %}

{% macro region_filter_setup_function() %}
  create or replace function risklens.security.region_filter(r string)
  returns boolean
  return exists (
    select 1 from risklens.security.region_access a
    where a.user_name = current_user() and (a.region = r or a.region = '*')
  )
{% endmacro %}

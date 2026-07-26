CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.collateral`
(
  collateral_id STRING OPTIONS(description=Collateral pledged against credit exposures — Basel III LGD mitigation),
  customer_id STRING,
  collateral_reference STRING,
  collateral_type STRING,
  collateral_sub_type STRING,
  basel_collateral_class STRING,
  eligibility_flag BOOL,
  currency STRING,
  original_value INT64,
  market_value INT64,
  valuation_date DATE,
  valuation_method STRING,
  next_valuation_date DATE,
  regulatory_haircut_pct FLOAT64,
  own_estimate_haircut FLOAT64,
  adjusted_value INT64,
  country_location STRING,
  legal_charge_type STRING,
  registration_number STRING,
  collateral_status STRING,
  pledge_date DATE,
  release_date STRING,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (collateral_id) NOT ENFORCED,
  CONSTRAINT fk_collateral_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-08-29T07:09:37.932Z
);




CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.collateral_allocation`
(
  allocation_id STRING OPTIONS(description=Collateral-to-exposure allocation — resolves M:M relationship),
  collateral_id STRING,
  exposure_id STRING,
  allocated_value INT64,
  allocation_pct FLOAT64,
  seniority_rank INT64,
  allocation_method STRING,
  effective_date DATE,
  expiry_date DATE,
  is_active BOOL,
  created_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (allocation_id) NOT ENFORCED,
  CONSTRAINT fk_collateral_allocation_collateral FOREIGN KEY (collateral_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.collateral`(collateral_id) NOT ENFORCED,
  CONSTRAINT fk_collateral_allocation_exposure FOREIGN KEY (exposure_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.credit_exposure`(exposure_id) NOT ENFORCED
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-08-29T07:10:57.885Z
);



CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.credit_event`
(
  event_id STRING OPTIONS(description=Credit events — default, delinquency, restructuring, watchlist),
  customer_id STRING,
  exposure_id STRING,
  event_type STRING,
  restructure_type STRING,
  default_definition STRING,
  event_date DATE,
  identification_date DATE,
  resolution_date DATE,
  days_past_due INT64,
  past_due_amount INT64,
  exposure_at_event INT64,
  concession_flag BOOL,
  recovery_amount INT64,
  loss_amount INT64,
  event_status STRING,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (event_id) NOT ENFORCED,
  CONSTRAINT fk_credit_event_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED,
  CONSTRAINT fk_credit_event_exposure FOREIGN KEY (exposure_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.credit_exposure`(exposure_id) NOT ENFORCED
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-08-29T07:49:10.761Z
);




CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.credit_exposure`
(
  exposure_id STRING OPTIONS(description=Credit exposure — all drawn credit products; IFRS 9 staging),
  customer_id STRING,
  facility_id STRING,
  exposure_reference STRING,
  product_type STRING,
  product_sub_type STRING,
  asset_class STRING,
  collateral_type STRING,
  currency STRING,
  original_amount INT64,
  outstanding_balance INT64,
  accrued_interest INT64,
  undrawn_balance INT64,
  interest_rate FLOAT64,
  effective_interest_rate FLOAT64,
  origination_date DATE,
  maturity_date DATE,
  first_payment_date DATE,
  last_payment_date DATE,
  ifrs9_stage INT64,
  stage_change_date DATE,
  sicr_flag BOOL,
  forbearance_flag BOOL,
  days_past_due INT64,
  ecl_12m INT64,
  ecl_lifetime INT64,
  exposure_status STRING,
  write_off_date DATE,
  write_off_amount INT64,
  reporting_date DATE,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (exposure_id) NOT ENFORCED,
  CONSTRAINT fk_credit_exposure_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED,
  CONSTRAINT fk_credit_exposure_facility FOREIGN KEY (facility_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.credit_facility`(facility_id) NOT ENFORCED
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-08-29T07:07:18.392Z
);




CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.credit_facility`
(
  facility_id STRING OPTIONS(description=Approved credit facility — approved limit framework per customer),
  customer_id STRING OPTIONS(description=),
  facility_reference STRING,
  facility_type STRING,
  sub_product STRING,
  currency STRING,
  reporting_currency STRING,
  approved_limit INT64,
  drawn_amount INT64,
  undrawn_amount INT64,
  credit_conversion_factor FLOAT64,
  contingent_liability_amt INT64,
  base_rate_type STRING,
  margin_rate FLOAT64,
  effective_rate FLOAT64,
  approval_date DATE,
  start_date DATE,
  expiry_date DATE,
  review_date DATE,
  facility_status STRING,
  is_committed BOOL,
  is_syndicated BOOL,
  syndicate_share_pct FLOAT64,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (facility_id) NOT ENFORCED,
  CONSTRAINT fk_credit_facility_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-08-29T06:58:47.451Z,
  description=Approved credit facility — approved limit framework per customer
);





CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.customer`
(
  customer_id STRING OPTIONS(description=Unique Identifier for a customer or party),
  customer_type STRING,
  customer_name STRING,
  short_name STRING,
  industry_code STRING,
  industry_desc STRING,
  customer_segment STRING,
  country_code STRING,
  domicile_country STRING,
  legal_entity_id STRING,
  internal_rating STRING,
  external_rating STRING,
  rating_agency STRING,
  pd_band STRING,
  is_defaulted BOOL,
  default_date DATE,
  watchlist_flag BOOL,
  relationship_manager STRING,
  business_unit STRING,
  group_parent_id STRING,
  onboarding_date DATE,
  last_review_date DATE,
  customer_status STRING,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (customer_id) NOT ENFORCED
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-08-29T06:52:45.427Z
);




CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.data_glossary`
(
  table_name STRING,
  physical_column STRING,
  data_type STRING,
  is_nullable STRING,
  business_entity STRING,
  business_term STRING,
  regulatory_tag STRING,
  confidence STRING,
  source_of_definition STRING,
  definition STRING,
  open_question STRING
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-09-01T06:33:09.863Z
);



CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.risk_assessment`
(
  assessment_id STRING OPTIONS(description=Risk assessment — IRB PD model outputs and scorecard results per customer),
  customer_id STRING,
  exposure_id STRING,
  model_id STRING,
  model_name STRING,
  model_version FLOAT64,
  model_type STRING,
  assessment_type STRING,
  rating_grade STRING,
  rating_score FLOAT64,
  pd_point_estimate FLOAT64,
  pd_lower_bound FLOAT64,
  pd_upper_bound FLOAT64,
  pd_through_the_cycle FLOAT64,
  pd_point_in_time FLOAT64,
  assessed_by STRING,
  approved_by STRING,
  assessment_date DATE,
  valid_from DATE,
  valid_to DATE,
  override_flag BOOL,
  override_reason STRING,
  created_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (assessment_id) NOT ENFORCED,
  CONSTRAINT fk_risk_assessment_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED,
  CONSTRAINT fk_risk_assessment_exposure FOREIGN KEY (exposure_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.credit_exposure`(exposure_id) NOT ENFORCED
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-08-29T07:51:52.236Z
);




CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.risk_metric_snapshot`
(
  metric_id STRING OPTIONS(description=Risk metric snapshot — PD/LGD/EAD/ECL/RWA per exposure per reporting period),
  exposure_id STRING,
  customer_id STRING,
  reporting_date DATE,
  pd_value FLOAT64,
  pd_type STRING,
  lgd_value FLOAT64,
  lgd_type STRING,
  ead_value INT64,
  maturity_years FLOAT64,
  ecl_12m INT64,
  ecl_lifetime INT64,
  ecl_applied INT64,
  discount_rate FLOAT64,
  ifrs9_stage INT64,
  rwa_amount INT64,
  capital_requirement INT64,
  risk_weight_pct FLOAT64,
  approach STRING,
  pd_model_version STRING,
  lgd_model_version STRING,
  calculation_run_id STRING,
  created_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (metric_id) NOT ENFORCED,
  CONSTRAINT fk_risk_snapshot_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED,
  CONSTRAINT fk_risk_snapshot_exposure FOREIGN KEY (exposure_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.credit_exposure`(exposure_id) NOT ENFORCED
)
OPTIONS(
  expiration_timestamp=TIMESTAMP 2026-08-29T07:54:05.598Z
);

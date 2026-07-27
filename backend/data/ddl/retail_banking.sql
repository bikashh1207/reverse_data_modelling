CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.customer`
(
  customer_id STRING OPTIONS(description=Unique identifier for the retail banking customer/party),
  tax_identifier STRING,
  first_name STRING,
  last_name STRING,
  date_of_birth DATE,
  customer_segment STRING,
  kyc_status STRING,
  kyc_verified_at TIMESTAMP,
  risk_rating STRING,
  citizenship STRING,
  is_active BOOL,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (customer_id) NOT ENFORCED
);

CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.account`
(
  account_id STRING OPTIONS(description=Deposit or checking account record held by a customer),
  customer_id STRING,
  account_number STRING,
  account_type STRING,
  account_status STRING,
  currency STRING,
  current_balance INT64,
  available_balance INT64,
  interest_rate FLOAT64,
  opened_date DATE,
  closed_date DATE,
  branch_code STRING,
  created_at TIMESTAMP,
  updated_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (account_id) NOT ENFORCED,
  CONSTRAINT fk_account_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED
);

CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.card`
(
  card_id STRING OPTIONS(description=Debit or credit payment card issued for an account),
  account_id STRING,
  customer_id STRING,
  card_number_masked STRING,
  card_type STRING,
  card_brand STRING,
  card_status STRING,
  daily_withdrawal_limit INT64,
  daily_pos_limit INT64,
  expiry_date DATE,
  issued_date DATE,
  is_contactless BOOL,
  created_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (card_id) NOT ENFORCED,
  CONSTRAINT fk_card_account FOREIGN KEY (account_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.account`(account_id) NOT ENFORCED,
  CONSTRAINT fk_card_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED
);

CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.transaction`
(
  transaction_id STRING OPTIONS(description=Financial ledger transaction record on an account),
  account_id STRING,
  card_id STRING,
  transaction_timestamp TIMESTAMP,
  transaction_type STRING,
  transaction_amount INT64,
  currency STRING,
  merchant_name STRING,
  merchant_category_code STRING,
  transaction_channel STRING,
  posting_date DATE,
  fee_amount INT64,
  is_settled BOOL,
  created_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (transaction_id) NOT ENFORCED,
  CONSTRAINT fk_transaction_account FOREIGN KEY (account_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.account`(account_id) NOT ENFORCED,
  CONSTRAINT fk_transaction_card FOREIGN KEY (card_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.card`(card_id) NOT ENFORCED
);

CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.payment_wire`
(
  wire_id STRING OPTIONS(description=Interbank electronic wire or SWIFT/SEPA transfer),
  transaction_id STRING,
  sender_account_id STRING,
  beneficiary_name STRING,
  beneficiary_iban_account STRING,
  beneficiary_bic_swift STRING,
  transfer_amount INT64,
  currency STRING,
  payment_reference STRING,
  wire_status STRING,
  clearing_system STRING,
  execution_date DATE,
  created_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (wire_id) NOT ENFORCED,
  CONSTRAINT fk_wire_transaction FOREIGN KEY (transaction_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.transaction`(transaction_id) NOT ENFORCED,
  CONSTRAINT fk_wire_sender FOREIGN KEY (sender_account_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.account`(account_id) NOT ENFORCED
);

CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.overdraft_limit`
(
  overdraft_id STRING OPTIONS(description=Credit overdraft facility attached to a deposit account),
  account_id STRING,
  approved_limit INT64,
  overdraft_interest_rate FLOAT64,
  collateralized_flag BOOL,
  facility_status STRING,
  effective_date DATE,
  review_date DATE,
  created_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (overdraft_id) NOT ENFORCED,
  CONSTRAINT fk_overdraft_account FOREIGN KEY (account_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.account`(account_id) NOT ENFORCED
);

CREATE TABLE `automated-data-modeling.reverse_data_modelling_poc.aml_alert`
(
  alert_id STRING OPTIONS(description=Anti-Money Laundering transaction monitoring alert),
  customer_id STRING,
  transaction_id STRING,
  alert_type STRING,
  risk_score INT64,
  alert_status STRING,
  investigator_notes STRING,
  flagged_at TIMESTAMP,
  resolved_at TIMESTAMP,
  created_at TIMESTAMP,
  source_system STRING,
  PRIMARY KEY (alert_id) NOT ENFORCED,
  CONSTRAINT fk_alert_customer FOREIGN KEY (customer_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.customer`(customer_id) NOT ENFORCED,
  CONSTRAINT fk_alert_transaction FOREIGN KEY (transaction_id) REFERENCES `automated-data-modeling.reverse_data_modelling_poc.transaction`(transaction_id) NOT ENFORCED
);

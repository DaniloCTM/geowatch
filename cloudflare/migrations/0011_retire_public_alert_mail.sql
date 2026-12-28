-- Remove only the retired email topic. Preserve contacts, consent, pins and other choices.
UPDATE subscriptions
SET settings = json_set(settings, '$.topics', json((
  SELECT json_group_array(value) FROM json_each(subscriptions.settings, '$.topics')
  WHERE value <> 'alert'
)))
WHERE EXISTS (SELECT 1 FROM json_each(subscriptions.settings, '$.topics') WHERE value = 'alert');

UPDATE signup_codes
SET settings = json_set(settings, '$.topics', json((
  SELECT json_group_array(value) FROM json_each(signup_codes.settings, '$.topics')
  WHERE value <> 'alert'
)))
WHERE EXISTS (SELECT 1 FROM json_each(signup_codes.settings, '$.topics') WHERE value = 'alert');

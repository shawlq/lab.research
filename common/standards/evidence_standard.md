# Evidence Card Standard

Each evidence card is a YAML file under `evidence/`.

Required fields:

- evidence_id
- title
- source.name / source.type / source.url
- research_topic
- key_findings (list)
- evidence_quality (high|medium|low)
- source_excerpt

Optional:

- technical_details
- limitations
- cross_validation
- related_questions
- published_at / accessed_at

Source types:

- official_document
- official_forum
- engineering_practice
- academic_paper
- technical_blog
- video
- community_discussion
- other

Validation rule: `source.url` must come from Search Provider results for the current session round.

# Applying the wallet patterns at frty2

## WAWM and duplicate WhatsApp messages

Use the WhatsApp message ID, scoped to the receiving account, to identify a repeated inbound message.
Persist the receipt and enqueue the work in one transaction so a duplicate delivery cannot enqueue a second reply.
If sending a reply can fail after the provider accepts it, reuse a stable outbound identifier where the provider supports it.

## Assure and dropped inspection calls

Checkpoint completed inspection steps under a stable inspection ID.
On reconnect, reload the checkpoint and resume at the first incomplete step. Reuse the step ID on retries so repeated submissions do not create duplicate results.

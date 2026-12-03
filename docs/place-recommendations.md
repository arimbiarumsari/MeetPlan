# Agenda-based place recommendations

MeetPlan uses the event name and description as the meeting agenda. The organizer
enters an area, opens **Tempat AI**, and searches. A local multilingual sentence
embedding model matches the agenda with venue categories. Photon supplies actual
OpenStreetMap places near the area resolved by Nominatim. There is no paid AI or
places API key. The feature does not use a generative model or claim that a venue
is open, free, accessible, reservable, or large enough for the group.

The organizer can choose one place, refresh suggestions without seeing the same
OSM IDs again, and make a location poll with the chosen place and alternatives.
The chosen place survives refresh and is prefilled at finalization. Participants
vote through the existing poll; the organizer remains responsible for the final
decision and checking the venue directly.

The local model is `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`
(Apache 2.0) through FastEmbed/ONNX. The Docker image includes its weights, so
runtime inference does not need a model API key. The search uses only a small,
user-triggered area lookup and caches it for ten minutes. Nominatim requests are
limited to one per second, use an identifying User-Agent, and have no autocomplete.
Photon is a free public demo endpoint; it may throttle or be unavailable. When a
provider fails, the UI reports it and the existing manual polling form still works.
The page displays OpenStreetMap attribution and links to its ODbL terms.

Sources: [Nominatim policy](https://operations.osmfoundation.org/policies/nominatim/),
[Photon API and terms](https://github.com/komoot/photon/blob/master/website/photon/index.html),
[OpenStreetMap copyright](https://www.openstreetmap.org/copyright),
[model card](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2).

The free APIs and local AI avoid additional API charges. The Azure VM still uses
the course subscription while it runs.

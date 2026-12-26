# Changelog

All notable changes to RAG_Wright are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project aims to follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.26.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.25.0...0.26.0) (2026-12-25)


### Features

* **WP-6:** Same and Judge, whether two answers agree and whether one is good enough ([2a37c05](https://github.com/fzaidi-dai/RAG_Wright/commit/2a37c05cfaa301df9831a86df56ee2d4458201f6))
* **WP-7:** Vote, the answer most of several attempts give, and a worker's temperature ([819718b](https://github.com/fzaidi-dai/RAG_Wright/commit/819718b3a47bfca8e4c784d53387e0033249a3b2))
* **WP-8:** BestOf, the answer of several attempts that meets the most of a judge's criteria ([041b390](https://github.com/fzaidi-dai/RAG_Wright/commit/041b390fa04e14f0d418c9656b8c7d269e53b2dc))
* **WP-9:** a cascade of any number of models, each of which may try again with the judge's reasons ([5722335](https://github.com/fzaidi-dai/RAG_Wright/commit/5722335c3f963ba831cb63180f0cc34b020d0b6e))


### Bug Fixes

* **PS-120:** the example desk reports similar tickets by site, and shows a question it stops on ([d6f2749](https://github.com/fzaidi-dai/RAG_Wright/commit/d6f27498bd6516c772d15518d2ee54e61cd97ec1))
* **WP-10c:** a model that tries again is asked for its whole report ([dc023ad](https://github.com/fzaidi-dai/RAG_Wright/commit/dc023adc7a5b477b3cb76b7dcd066196401dc5bb))

## [0.25.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.24.0...0.25.0) (2026-12-25)


### Features

* **api:** agent runs can be kept in PostgreSQL, searched and totalled (AT-3b) ([34c01b4](https://github.com/fzaidi-dai/RAG_Wright/commit/34c01b443cb157de712df27100d08244d36112d1))
* **api:** two evals can be compared case by case, before and after a change (EF-4) ([c6064a0](https://github.com/fzaidi-dai/RAG_Wright/commit/c6064a0102f7b21407fae1aa4d76b64e0c654c69))
* **CV-1:** one view registry on AgentDefinition, shared with the operations server (ADR-0166) ([6b65544](https://github.com/fzaidi-dai/RAG_Wright/commit/6b65544b28b0b0c7c2756ac000fcac999d7168be))
* **CV-2:** a viewed tool's result reaches the client as a view run event (ADR-0166) ([b2b3dc0](https://github.com/fzaidi-dai/RAG_Wright/commit/b2b3dc0976ff654f8c740ddfa8445865119dc196))
* **CV-3:** AgentDoor.view_resource and call_from_view, the host's server calls for a product's own chat (ADR-0166) ([4e78646](https://github.com/fzaidi-dai/RAG_Wright/commit/4e78646d59befcbc8c957db81d72fa81a900bebc))
* **CV-4:** a reference host for MCP App views in a product's own chat (ADR-0166) ([3442825](https://github.com/fzaidi-dai/RAG_Wright/commit/34428252b1475e73e2ec0e75d0cf5ee325603b6f))
* **CV-5:** MCP servers as a tool surface, with the caller's credentials and the served views (ADR-0166) ([95b1a80](https://github.com/fzaidi-dai/RAG_Wright/commit/95b1a80ca6f6fca4f75050faff18a7d51271ec35))
* **CV-6:** function capabilities and agent skills served over MCP (ADR-0166) ([db7f550](https://github.com/fzaidi-dai/RAG_Wright/commit/db7f550a17b7fca378356c5bf04a28ff4bdc1a5a))
* **harness:** a cascade's first member may be a route, so one of several cheap models tries (WP-4b) ([575f2b3](https://github.com/fzaidi-dai/RAG_Wright/commit/575f2b344b3e72518323130bd3aeb15deecce5a9))
* **harness:** a cheap member tries first, and the task moves up once when its attempt is not accepted (WP-4) ([d3677bc](https://github.com/fzaidi-dai/RAG_Wright/commit/d3677bcd8449e1ff88c5dd10ff880a02b4927fd8))
* **harness:** a model's profile can say how long one agent call may take (PS-110) ([7253e3d](https://github.com/fzaidi-dai/RAG_Wright/commit/7253e3d2bf3943d09e8dfc57084624320b385ca5))
* **harness:** a product's agent can be run on its eval cases, changing nothing (EF-3) ([fcaceef](https://github.com/fzaidi-dai/RAG_Wright/commit/fcaceefcaf0d74ee5cd9399fe5723c8fc66d01fe))
* **harness:** a route's choice declared by kind of task and checked in code (MR-6) ([d56b174](https://github.com/fzaidi-dai/RAG_Wright/commit/d56b174bb9e9fa45380f10ca02aaafecdc8bd923))
* **harness:** a run carries its verdict, however late it is given (AT-4) ([40d02a7](https://github.com/fzaidi-dai/RAG_Wright/commit/40d02a77ed019f367e9d7a842f01db3ec0dc7ae5))
* **harness:** a run leaves one linked ATIF record, however often it is resumed (AT-2) ([5ea65ac](https://github.com/fzaidi-dai/RAG_Wright/commit/5ea65ac49e607416185f70f342f7ea1c552c462e))
* **harness:** every agent run can leave a full ATIF record (AT-1) ([cda61f7](https://github.com/fzaidi-dai/RAG_Wright/commit/cda61f705fd8b331d8122aad2477ad5f9ba171d4))
* **harness:** grade a tier's rules N per decision-model call and fall back per rule (PS-104) ([ce86697](https://github.com/fzaidi-dai/RAG_Wright/commit/ce86697bf65e0e7396bce040c14c3f3c6c6c688a))
* **harness:** hand back a graded tier's recording and regrade it offline (PS-102) ([5a2caf6](https://github.com/fzaidi-dai/RAG_Wright/commit/5a2caf6326fc789f723e95d44c0d3dc898a26863))
* **harness:** judged answers become eval cases a reviewer completes (EF-2) ([e6f7245](https://github.com/fzaidi-dai/RAG_Wright/commit/e6f724563b7acf671ddf798a15f364fd8c680d82))
* **harness:** members of a pattern are seen in the run events and in Langfuse (WP-3) ([6c01639](https://github.com/fzaidi-dai/RAG_Wright/commit/6c016395ee25a1aa3bf1b1e3ccc111acefd942c5))
* **harness:** run records hold no secrets, name their tenant, and go to a store of the product's choice (AT-3a) ([b9a229a](https://github.com/fzaidi-dai/RAG_Wright/commit/b9a229a55c56d940394dcef273987a01fd044b95))
* **harness:** spend caps for a day, a week or a month, for the deployment and each tenant (MR-7) ([ede8e4a](https://github.com/fzaidi-dai/RAG_Wright/commit/ede8e4a05e5c15de34584ad0fac0b3b5083ad359))
* **harness:** the answers judged wrong can be read back from the runs' records (EF-1) ([40dffc2](https://github.com/fzaidi-dai/RAG_Wright/commit/40dffc2d57434f487d1407be2de7c034378e6ce9))
* **harness:** the decision model's grading state has its own bound (PS-103) ([885abe8](https://github.com/fzaidi-dai/RAG_Wright/commit/885abe803b7327a16a0e161d8b238fb33fd9bdeb))
* **models:** prices, context and cached tokens on model profiles, and three profiles for routing (MR-1) ([08b0d5f](https://github.com/fzaidi-dai/RAG_Wright/commit/08b0d5ffd8d66a2ed787c7ab20fff0d8e2d5c36f))
* **PS-99:** deepseek-flash is the default model; every model call is traced (ADR-0165) ([bc2df72](https://github.com/fzaidi-dai/RAG_Wright/commit/bc2df72841ba6fa99b9294d1053f6819a5eb786c))


### Bug Fixes

* **api:** several servers can open a new SQLite credit ledger at the same moment ([07d94d4](https://github.com/fzaidi-dai/RAG_Wright/commit/07d94d423db51286c676e38533d6faf24417abb1))
* **harness,tracing:** review of PS-113 to PS-115, with their docs and skills ([4500d5f](https://github.com/fzaidi-dai/RAG_Wright/commit/4500d5f8c9e7215f0d56a7866ee95efb4b93e7a4))
* **harness:** a model call counts towards the budget when it starts (WP-1) ([2cb032c](https://github.com/fzaidi-dai/RAG_Wright/commit/2cb032cabc635fa954ef4846251849424e9df55d))
* **harness:** a nested agent's calls count against its caller as they are made (WP-1b) ([a48f4b9](https://github.com/fzaidi-dai/RAG_Wright/commit/a48f4b93e133a80fde3a461aea57f249cbfa1397))
* **harness:** a program stopped by its time limit is told so, not that it deadlocked (PS-115) ([2fd3aa1](https://github.com/fzaidi-dai/RAG_Wright/commit/2fd3aa136a0ca82f675e3e6d57922f56e662a942))
* **harness:** a QuickJS program reads a large tool result quickly, on its own clock (PS-114) ([9af7633](https://github.com/fzaidi-dai/RAG_Wright/commit/9af763302135a65037fb1308bfc025ea40a4c939))
* **harness:** a run closes what its workers opened, however it ends (PS-116) ([52921e1](https://github.com/fzaidi-dai/RAG_Wright/commit/52921e1547054d8e6f6743ddd859c4b972555f39))
* **harness:** a run stopped by a per-invocation cap is cut off, not complete (WP-1c) ([82c760b](https://github.com/fzaidi-dai/RAG_Wright/commit/82c760bb90f90f7411b7b77b71d60a8d4851b191))
* **harness:** a served tool is held by its exposed name; McpToolSurface.connect(only=) (PS-107) ([aef5b58](https://github.com/fzaidi-dai/RAG_Wright/commit/aef5b5835c92a92fc1b357720b76bb4c61e52f54))
* **harness:** a snapshot the provider no longer has costs a run its files, not the run (PS-117a) ([1be4b2c](https://github.com/fzaidi-dai/RAG_Wright/commit/1be4b2cde797d318b7571f23a070a4cc416056d6))
* **harness:** a worker entry that reported is complete; its report type is named to the checkpointer (PS-108) ([f80a4e8](https://github.com/fzaidi-dai/RAG_Wright/commit/f80a4e8ebd35c821e94a6b5aeca38bfc6c1a7c52))
* **harness:** an orchestrator that opens the run takes its first step itself, so it can ask (AG-5a) ([7fef9cf](https://github.com/fzaidi-dai/RAG_Wright/commit/7fef9cffa2d3bf37f224cbd87c8d62461fb5ae16))
* **harness:** check a list of identifiers element by element (PS-101) ([e56c72a](https://github.com/fzaidi-dai/RAG_Wright/commit/e56c72ad823b0b5ed1c1cc00f2d525e476004f58))
* **harness:** record a refused tool call and detect reaching elsewhere after one (PS-100) ([ace9795](https://github.com/fzaidi-dai/RAG_Wright/commit/ace979524b6b234d706458d7df93269ec39e3a10))
* **harness:** regrade returns a failed grading as a grader_error verdict (PS-105) ([6c94d3e](https://github.com/fzaidi-dai/RAG_Wright/commit/6c94d3e4357ebad5e595b8b04adc6bc34fb9d552))
* **harness:** the question encoder loads only for an agent whose tools ask a question (PS-109) ([d446fcd](https://github.com/fzaidi-dai/RAG_Wright/commit/d446fcdbcf739570ce195317afc10fd8ede6e156))
* **harness:** what a run had before it asked the person is there after the answer (PS-117) ([238133d](https://github.com/fzaidi-dai/RAG_Wright/commit/238133d40c793575d6a8164c4a112f9500c74fb3))
* **models:** a streamed agent turn records its served model once (PS-106) ([7c4226b](https://github.com/fzaidi-dai/RAG_Wright/commit/7c4226bf87ad1300e3c7039369e1c57a29d12cd3))
* **models:** the jev-latest decision profile names a model that exists, and has a fallback (PS-111) ([38cca44](https://github.com/fzaidi-dai/RAG_Wright/commit/38cca44660c3e21fb9ea422294de778f2f1e1e28))
* **sandboxes:** a sandbox whose setting up fails is ended, not left running (PS-118) ([9667157](https://github.com/fzaidi-dai/RAG_Wright/commit/9667157f014659dcd7c8941c54642310ecb0394b))
* **tracing:** no secret reaches Langfuse, at any trace level (PS-113) ([322406c](https://github.com/fzaidi-dai/RAG_Wright/commit/322406cdf7cc283040e784761826ad23c8f4e7ed))

## [0.24.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.23.0...0.24.0) (2026-12-17)


### Features

* **MA-1:** views on served MCP tools (HtmlView, PrefabView, add_views; the rag-wright[apps] extra) ([e49e9d6](https://github.com/fzaidi-dai/RAG_Wright/commit/e49e9d63f5f1e538999312cbe41c3ec2b4171c2b))
* **MA-2:** calls from a view keep scope, payment and a text answer; Prefab's placeholder refused ([3ea27a4](https://github.com/fzaidi-dai/RAG_Wright/commit/3ea27a4026c21cfdbb5d6902ec3c44bf78896ce8))
* **MA-3:** the engine's run view for the agent server (build_agent_mcp(view=True)) ([8194d95](https://github.com/fzaidi-dai/RAG_Wright/commit/8194d95684f91a8f03661170307e637846b2e45e))
* **models:** register DeepSeek V4.1 Flash 1214 and the deepseek-flash-latest alias ([619f197](https://github.com/fzaidi-dai/RAG_Wright/commit/619f1974abcfa90f8452a00f45aba0bf09ad9d02))
* **openai 3:** support openai 3 alongside 2; the harness recorder keeps cancelled attempts as abandoned on langchain-core 1.9 ([0ac42ef](https://github.com/fzaidi-dai/RAG_Wright/commit/0ac42ef829f375347bd9e7490c17bad902ca41ab))


### Bug Fixes

* **ARD-091:** publish skills under ARD v0.91's application/agent-skills+md ([0166021](https://github.com/fzaidi-dai/RAG_Wright/commit/016602196c04ccb372fb8ac488c08318e52f1a7e))

## [0.23.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.22.0...0.23.0) (2026-12-14)


### Features

* **AG-1:** the agent capability kind, with its typed boundary on the manifest (ADR-0161, ADR-0041) ([b975ab0](https://github.com/fzaidi-dai/RAG_Wright/commit/b975ab0948e9840688e1ff434bef1c160750451d))
* **AG-2:** agent capabilities invoked by name; the worker entry; suspend and resume (ADR-0161) ([2c51d67](https://github.com/fzaidi-dai/RAG_Wright/commit/2c51d67de0a47379afd6742ccfc874c61ebb3cf0))
* **AG-3:** harnesses nest; limits down, spend and questions up, depth-capped (ADR-0161) ([2650046](https://github.com/fzaidi-dai/RAG_Wright/commit/26500466a7764cfa3e22f3bf163a55fbd946bdf4))
* **AG-4:** agent cards published with their contracts; agent capabilities served over MCP (ADR-0161) ([653ce1e](https://github.com/fzaidi-dai/RAG_Wright/commit/653ce1e41414958a4505f68e6541f90946328547))
* **AG-5:** a worked agent capability on public data, its live eval; a program's call always runs (ADR-0161) ([bb3921b](https://github.com/fzaidi-dai/RAG_Wright/commit/bb3921ba82d8777fed912f95393453942ae6c76f))
* **AG-C1:** a worker may act by writing code, in QuickJS, with every call the run's (ADR-0161) ([c0447ce](https://github.com/fzaidi-dai/RAG_Wright/commit/c0447cef6f044d4510200f78e4d2eff71773d474))
* **AG-C2:** sandbox profiles and the Modal backend; a worker may run Python in one (ADR-0161) ([6aeb51c](https://github.com/fzaidi-dai/RAG_Wright/commit/6aeb51c4c3451b9023f5c7ceee942fadc9a70787))
* **AG-C3:** sandboxed Python calls the worker's tools through the host (ADR-0161) ([3b99ba8](https://github.com/fzaidi-dai/RAG_Wright/commit/3b99ba885a533d1f4c910d1f63540457afe2d861))
* **AG-C4:** RLM as a code-acting mode; one llm_query shared with the engine's RLM; KI-1 lock lifted (ADR-0161) ([4143bdf](https://github.com/fzaidi-dai/RAG_Wright/commit/4143bdf2df7c8ea09e88d5ba971f207d05e7e655))
* **AG-C5:** Daytona as the second sandbox provider, by profile alone (ADR-0161) ([8521eed](https://github.com/fzaidi-dai/RAG_Wright/commit/8521eed060f0c72e0d06861bd28f7fcf54769b58))
* **CM-1:** the chat-manager talks, delegates and relays; every operation is a worker's (ADR-0160) ([636656f](https://github.com/fzaidi-dai/RAG_Wright/commit/636656fc2ae6bce1abaed6357ca57c3942dfc50c))
* **CR-1:** every call served over MCP is metered to a usage record (ADR-0162) ([f6d9572](https://github.com/fzaidi-dai/RAG_Wright/commit/f6d9572f4af049048d92bce575528bef07ad0f0f))
* **CR-2:** the direct capability server serves many tenants and many capabilities (ADR-0162) ([4a48133](https://github.com/fzaidi-dai/RAG_Wright/commit/4a481339e6dde511106626c2e070bdf6d0931639))
* **CR-3:** an optional price in credits on a capability, published on its card (ADR-0162) ([7b9ef3f](https://github.com/fzaidi-dai/RAG_Wright/commit/7b9ef3f246a1c5c81f06afbc42a88e74a5d62873))
* **CR-4:** the credit ledger, its SQLite and in-memory forms and its conformance check (ADR-0162) ([aee4127](https://github.com/fzaidi-dai/RAG_Wright/commit/aee4127dab29bea9bc457d5e36fbacdc5f48892c))
* **CR-5:** charge each MCP call from prepaid credits, refusing before it runs (ADR-0162) ([d8dbb32](https://github.com/fzaidi-dai/RAG_Wright/commit/d8dbb32091b8f1f68bdce531147a23da657a9def))
* **CR-6:** credits bought with Stripe Checkout, granted from its signed webhook (ADR-0162) ([58fcaba](https://github.com/fzaidi-dai/RAG_Wright/commit/58fcaba85f344e1f1600f3f4a620500b08a53830))
* **CR-7:** typed inputs and long agent runs on the direct capability server (ADR-0162) ([afcc9ed](https://github.com/fzaidi-dai/RAG_Wright/commit/afcc9ed05aa271b4b6e1be5da1dad9886db944f3))
* **CR-8:** an MCP front for a remote product backend, as a skill section and template (ADR-0162) ([2805d87](https://github.com/fzaidi-dai/RAG_Wright/commit/2805d873db0364bf7a44f2c86cdb0ea91403a28d))
* **CR-9:** the plate desk sold by the call, end to end; MCP credits complete (ADR-0162) ([0e45d3f](https://github.com/fzaidi-dai/RAG_Wright/commit/0e45d3f77dd40b5755fe446ce2e857fae8d6b7ef))
* **MCP-1:** the harness behind one door, entry tier by configuration, served over MCP ([129905d](https://github.com/fzaidi-dai/RAG_Wright/commit/129905d5171c63633c8e2e6b11a77d7e8f8132c4))
* **MCP-2:** ask an MCP client inline when it can be asked ([e360c72](https://github.com/fzaidi-dai/RAG_Wright/commit/e360c7223760ec6988166efc652323f7efc6a560))
* **MCP-3:** long runs over MCP: progress, MCP tasks, background runs, liveness on Valkey ([18d9e39](https://github.com/fzaidi-dai/RAG_Wright/commit/18d9e39c081cbd48fefa51f7e37a8d5af54944aa))
* **MCP-4:** a product's operations as typed MCP tools beside its agent ([df39cc9](https://github.com/fzaidi-dai/RAG_Wright/commit/df39cc9e73a80040f0bc50a1e8d31d3d31d9ed2a))
* **MCP-5:** OAuth 2.1 for the MCP servers, by configuration, for Claude and ChatGPT ([beae3c4](https://github.com/fzaidi-dai/RAG_Wright/commit/beae3c41d5237e25db01dc769e1e123991781f97))
* **OD-10a:** review export and import for ontology proposals (FR-C.8, ADR-0163) ([6d67504](https://github.com/fzaidi-dai/RAG_Wright/commit/6d675045fd699901bb0f910c3e4d298e49a1fbf9))
* **OD-10b:** ontology_registry_derivation as a registered subgraph (FR-C.8, ADR-0163) ([6cc604b](https://github.com/fzaidi-dai/RAG_Wright/commit/6cc604ba115c9688f9c34e93c3ead2558bfd7ab8))
* **OD-11:** ontology derivation guide, skill and worked example (FR-C.8, ADR-0163) ([2b69354](https://github.com/fzaidi-dai/RAG_Wright/commit/2b6935458faaeaad04ea0e70aad3a1bbe0707eb2))
* **OD-13:** ontology review queue and ingestion flag hook (FR-C.8, ADR-0163) ([d6f5fc4](https://github.com/fzaidi-dai/RAG_Wright/commit/d6f5fc4234c48ed2260b34d215afdd041977fa41))
* **OD-14:** apply a review decision as a one-term update (FR-C.8, ADR-0163) ([037392c](https://github.com/fzaidi-dai/RAG_Wright/commit/037392c85cddec3b019ec9728315382a0182d349))
* **OD-15:** the ontology review loop as agent tools (FR-C.8, ADR-0163) ([96d2520](https://github.com/fzaidi-dai/RAG_Wright/commit/96d2520021e48dfcbe83a07eb7bb70f8984292a6))
* **OD-16:** question coverage into the review queue (FR-C.8, ADR-0163) ([2963196](https://github.com/fzaidi-dai/RAG_Wright/commit/2963196edc2fc48920dbccefdfc3388bf664d132))
* **OD-17:** review drift on deltas (FR-C.8, ADR-0163) ([2c161da](https://github.com/fzaidi-dai/RAG_Wright/commit/2c161da496acc61c40b2190fc9d0de99a7a2a129))
* **OD-19a:** read an OKF bundle into the derivation's units (FR-C.8, ADR-0163) ([cd1f0df](https://github.com/fzaidi-dai/RAG_Wright/commit/cd1f0df4951c1fddb61f543d567c181aa843eecc))
* **OD-19b:** OKF concept types as classes (FR-C.8, ADR-0163) ([c60b081](https://github.com/fzaidi-dai/RAG_Wright/commit/c60b081d2c49da3adcba37bbdb35b67a330623d5))
* **OD-19c:** OKF # Schema tables as classes and properties (FR-C.8, ADR-0163) ([ced3625](https://github.com/fzaidi-dai/RAG_Wright/commit/ced36254a5e016bbc875cbbdcb1abfbec0315c6f))
* **OD-19d:** OKF nested fields as classes, declared terms keep their form, bundle gaps as source issues (FR-C.8, ADR-0163) ([8a7a6a0](https://github.com/fzaidi-dai/RAG_Wright/commit/8a7a6a063249c6af71078283663e7c5511f32cbb))
* **OD-2:** the ontology derivation eval and its three-step term matcher (FR-C.8, ADR-0163) ([cf66d5d](https://github.com/fzaidi-dai/RAG_Wright/commit/cf66d5debf99ff8b4ce68cbc38076abe3f944b7e))
* **OD-4:** Propose terms per unit and Ground them on verbatim quotes (FR-C.8, ADR-0163) ([f5da13e](https://github.com/fzaidi-dai/RAG_Wright/commit/f5da13ecc6f85dac8bc8105eca394bc9c2dbae90))
* **OD-5:** Consolidate grounded candidates into one term per concept (FR-C.8, ADR-0163) ([d48ddec](https://github.com/fzaidi-dai/RAG_Wright/commit/d48ddecceff4c5a134493d808d170115d0cb0049))
* **OD-6:** Link consolidated terms to the seed; text-supported gold and factored recall (FR-C.8, ADR-0163) ([290588c](https://github.com/fzaidi-dai/RAG_Wright/commit/290588c31898b5c261c833a13211885dda23c9ae))
* **OD-7a:** Judge each consolidated term: domain term and kind (FR-C.8, ADR-0163) ([8f244ab](https://github.com/fzaidi-dai/RAG_Wright/commit/8f244ab148878c3e1f85d5260df123017ddf6013))
* **OD-7b:** Propose reads a term sheet of the nearest seed terms (FR-C.8, ADR-0163) ([2edc6f7](https://github.com/fzaidi-dai/RAG_Wright/commit/2edc6f71ee7656b256b2a6b4c72264c35eb3cbc4))
* **OD-7c:** placement diagnostics; attachment gates parents, domains and ranges (FR-C.8, ADR-0163) ([3ee6fc2](https://github.com/fzaidi-dai/RAG_Wright/commit/3ee6fc2b73628a181b5f603754b6e1d32d9d0fda))
* **OD-7d:** parent choice as ranking among seed candidates (FR-C.8, ADR-0163) ([2798478](https://github.com/fzaidi-dai/RAG_Wright/commit/27984781e98afb2a40ba59ebc54670927c795e05))
* **OD-7e:** one termhood test in Judge (FR-C.8, ADR-0163) ([eb69b7b](https://github.com/fzaidi-dai/RAG_Wright/commit/eb69b7b7750291a097d2d7fd6bdb7b9c624dc3f2))
* **OD-8:** emit additions .ttl and schema proposals (FR-C.8, ADR-0163) ([c9cd7f4](https://github.com/fzaidi-dai/RAG_Wright/commit/c9cd7f406f587a692c8266896f4945613ed6601e))
* **OD-9b:** declared types, a live PostgreSQL catalog and keys inferred from the data (FR-C.8, ADR-0163) ([dfc3a28](https://github.com/fzaidi-dai/RAG_Wright/commit/dfc3a28e813b22c0c18fb02ed04cbf4c4d7ff6b5))
* **OD-9:** deterministic SQL DDL schema importer (FR-C.8, ADR-0163) ([7b20e0a](https://github.com/fzaidi-dai/RAG_Wright/commit/7b20e0a3ac582df0835306c6e2a1bae2f867a0ac))


### Bug Fixes

* **OD-15:** never place a term under a narrower kind of itself (FR-C.8, ADR-0163) ([58f6ec5](https://github.com/fzaidi-dai/RAG_Wright/commit/58f6ec5204d502c59189536024db41210d3da548))
* **sandboxes:** Daytona close waits for the delete; live suites check nothing is left running (ADR-0161) ([aa12739](https://github.com/fzaidi-dai/RAG_Wright/commit/aa1273979b1e93bfe5bf5815750bf9a52caa3f14))

## [0.22.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.21.0...0.22.0) (2026-12-06)


### ⚠ BREAKING CHANGES

* **RX-4:** rag_wright.packs, rag_wright.api.load_reference_pack and reference_pack are removed (ADR-0150); the pack lives on as rulewright_reference in its own project. The engine no longer depends on docling-graph, google-cloud-storage, laya, pyshacl or scikit-learn (declare them yourself if you import them), and now declares rdflib, which it imports. 413 files deleted; docs, skills, README and CLAUDE.md name only what exists. Wheel 1.08 MB -> 0.70 MB (289 -> 175 files); suite 2,169 passed; live checks pass here and in the reference repo.

### Features

* **GR-10a:** build_capability_mcp and the harness report are public; no task ids in the reference ([24a2d96](https://github.com/fzaidi-dai/RAG_Wright/commit/24a2d961de308d80cea63c931849ae0b97e25918))
* **GR-1b:** a product declares its own company forms ([9f11a34](https://github.com/fzaidi-dai/RAG_Wright/commit/9f11a34aa545396a292d5529b0ac575183ef1894))
* **MD-2:** the web-app recipe, its Modal template and AST guards ([03ea81e](https://github.com/fzaidi-dai/RAG_Wright/commit/03ea81e0e77c4fb0b777361fff58947fa4bcdb50))
* **MD-4:** the job recipe, its Modal template and job AST guards ([8832b5d](https://github.com/fzaidi-dai/RAG_Wright/commit/8832b5d3338387034d5bfb61aa27cb9b6bc79fc2))
* **MD-6:** the model server is model-neutral; template moved, vLLM image pinned ([1625a4c](https://github.com/fzaidi-dai/RAG_Wright/commit/1625a4c151ce689057346be382b25b6d6f54ef9d))
* **PS-30:** PDF parses in worker processes ([63e7e8d](https://github.com/fzaidi-dai/RAG_Wright/commit/63e7e8d9d94b9014b38298a56ab23162689df627))
* **RX-1:** a neutral quickstart the engine owns ([eafbc29](https://github.com/fzaidi-dai/RAG_Wright/commit/eafbc29f5fd4f22ca88ec9548f9ffae7306bd530))
* **RX-4:** the reference pack leaves the engine ([6588958](https://github.com/fzaidi-dai/RAG_Wright/commit/6588958cd7a0da03c560284b8b3945cfcc742009))


### Bug Fixes

* **GR-1a:** entity keys keep non-ASCII names ([43bfe36](https://github.com/fzaidi-dai/RAG_Wright/commit/43bfe36749311b292a4088e3820acbed3a5ea2e5))
* **GR-3a:** unreadable OCR pages reach the ingest report; a product judges invented pages ([3c6e865](https://github.com/fzaidi-dai/RAG_Wright/commit/3c6e865a8fdcfbfe48190b15016d279ef4d35564))
* **GR-3b:** without a page judge an unreadable page's vision text is kept and flagged ([b2040da](https://github.com/fzaidi-dai/RAG_Wright/commit/b2040da6450d73339633f84b7a9100309b273f55))
* **MD-3:** the web-app template deployed live; --no-sources and a per-dependency install layer ([85e121b](https://github.com/fzaidi-dai/RAG_Wright/commit/85e121b062ecd7e59730bc8850b1c6e28a8d01d9))
* **MD-7:** a small model live on an L4; sync tag path and status polling fixed ([f069705](https://github.com/fzaidi-dai/RAG_Wright/commit/f0697055105adb13649badad6be4f1a50ae837b4))
* **RX-1b:** a paragraph Docling splits into an inline group is one content item ([0d818a9](https://github.com/fzaidi-dai/RAG_Wright/commit/0d818a9ad894acba37114017c6b4f6dd05bfc115))
* **RX-3a:** bound openai below 3, the major the engine is not tested on ([d13bea7](https://github.com/fzaidi-dai/RAG_Wright/commit/d13bea76c39a9007dabf7901c8ea19dcbbab7245))

## [0.21.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.20.1...0.21.0) (2026-12-04)


### ⚠ BREAKING CHANGES

* **PS-85:** rag_wright.pack_sdk no longer exports profile_for; import it from rag_wright.api.
* **PS-84:** orchestrator_direct, orchestrator_reachable, bridged_tools and js_name are removed, with harness.interpreter; the orchestrator no longer runs operations no worker holds.
* **PS-96:** large tool results are held in the LangGraph store; `build_chat_agent` with a durable checkpointer and no `store=` refuses to build. Pass a durable store beside it, or set `AgentDefinition.hold_over=None`.
* **PS-96:** held results are not removed with a thread; call `forget_held(store, thread_id)` (`aforget_held` on an async store) wherever you remove one.
* **PS-80:** `MODEL_CALLS_PER_RUN` / `TOOL_CALLS_PER_RUN` are renamed `MODEL_CALLS_PER_INVOCATION` / `TOOL_CALLS_PER_INVOCATION` (`rag_wright.harness.errors`); a run's own bound is `AgentDefinition.budget`.
* **PS-91:** a paused run resumed on a fresh agent needs the same `seen=WhatTheRunCalled()` it started with, beside `ledger=` and `spent=`, or calls the paused half made run again.
* What to change, and the behaviour you will see with no change: `docs/specs/public-surface/migration-0.21.0.md`.

### Features

* **PS-78:** a worker reasons with its own model ([50e4770](https://github.com/fzaidi-dai/RAG_Wright/commit/50e4770b86398652465bf033142ed5fcf5d39a95))
* **PS-79:** grading by the decision model ([f13ddf8](https://github.com/fzaidi-dai/RAG_Wright/commit/f13ddf8ae59722ebf4407c16937c7129f4432b90))
* **PS-80:** the run's protections see tiers and resumed turns ([18a3e13](https://github.com/fzaidi-dai/RAG_Wright/commit/18a3e134d867f154b82ed7df4356c175fce2621c))
* **PS-83:** a paused run says what it is waiting on ([76e9666](https://github.com/fzaidi-dai/RAG_Wright/commit/76e966636217035aed4b849a6b928029c51705ed))
* **PS-84:** the orchestrator plans and dispatches, never executes ([691ade6](https://github.com/fzaidi-dai/RAG_Wright/commit/691ade6cb7241ee80677138408dec810e980cd2e))
* **PS-86:** the orchestrator's dispatches are bounded per run ([c515571](https://github.com/fzaidi-dai/RAG_Wright/commit/c515571405b649cbe50d6707cd60613f4628e321))
* **PS-87:** a chat-manager with no direct operations is not offered answer ([00ec134](https://github.com/fzaidi-dai/RAG_Wright/commit/00ec13429af4f28d624c1ba717b242b65c02edf9))
* **PS-88:** the run's call budget is per question, and a stop carries what came back ([95316cd](https://github.com/fzaidi-dai/RAG_Wright/commit/95316cdcaca3ceb12af278c3e3c817dc27e321fe))
* **PS-89:** a decision model that is down falls back, and the outage is visible ([e05e375](https://github.com/fzaidi-dai/RAG_Wright/commit/e05e375218b1b74ef13707bcf1b1f433eb2a6f02))
* **PS-90:** a quoted repeat says what it quotes, and a context that never saw the result gets all of it ([2860f14](https://github.com/fzaidi-dai/RAG_Wright/commit/2860f14db752e544056edb354b3050cece60c099))
* **PS-91:** a resumed run knows what it already asked for ([a3f9c59](https://github.com/fzaidi-dai/RAG_Wright/commit/a3f9c596339e9171d19edd57722fe8712c9459c5))
* **PS-95:** the decision model grades from the run as named fields; a decision-model skill ([0fb7052](https://github.com/fzaidi-dai/RAG_Wright/commit/0fb70520ef2c21efc62b7368b015d2c56444dd45))
* **PS-96:** large results passed by reference, held in the LangGraph store ([383f506](https://github.com/fzaidi-dai/RAG_Wright/commit/383f5066d02333e2b2b9e5b56e9ab29fd96f5a27))
* **PS-97:** two calls written differently that ask the same question ([b609444](https://github.com/fzaidi-dai/RAG_Wright/commit/b609444cd84798350023aaa1bebb591bbd3c451d))


### Bug Fixes

* **PS-74:** a model told it is repeating is made to answer ([a77d6dd](https://github.com/fzaidi-dai/RAG_Wright/commit/a77d6dd599a5ed8c1af1facb6a9d8d8fb376fd17))
* **PS-76:** a chat-manager handed a report answers from it ([d69762d](https://github.com/fzaidi-dai/RAG_Wright/commit/d69762db79d66323fcf5e77088cfb734ae81de6a))
* **PS-77:** D1 offers the product's direct tools ([3e44c3b](https://github.com/fzaidi-dai/RAG_Wright/commit/3e44c3b3d5b0d6a388c3ca541d2edcf2ee2b220c))
* **PS-81:** a resumed dispatch carries the answer; a worker stops searching its filesystem ([bfa5e02](https://github.com/fzaidi-dai/RAG_Wright/commit/bfa5e02930a39c7ff0f691aff67e550d846b448d))
* **PS-85:** profile_for on one public tier ([f0bc144](https://github.com/fzaidi-dai/RAG_Wright/commit/f0bc144acc42d841f026a7b94aab7847bc371f47))
* **PS-92:** a plan paused by a worker's question continues where it stopped ([82801ff](https://github.com/fzaidi-dai/RAG_Wright/commit/82801fffb120029306b1510c3e27a7493d8dff42))
* **PS-93:** a reply that does nothing never runs a tool and cannot loop a tier ([60778bf](https://github.com/fzaidi-dai/RAG_Wright/commit/60778bf48d9a979dd16276b00ba1af1e681e28ac))
* **PS-94:** a tool call written as text is not an answer ([73fb9e6](https://github.com/fzaidi-dai/RAG_Wright/commit/73fb9e6258c412f667a2517a46089e345e91872a))
* the default decision model is jev-1.14, Jev having returned (ADR-0147 addendum) ([116e489](https://github.com/fzaidi-dai/RAG_Wright/commit/116e489a52165a3c348670b380eb586830256f4a))
* the default decision model is pplx-decider-v1.2 while Jev is unavailable (ADR-0147) ([9d4cae5](https://github.com/fzaidi-dai/RAG_Wright/commit/9d4cae57f970246711dd785af2844e5bfde64d19))

## [0.20.1](https://github.com/fzaidi-dai/RAG_Wright/compare/0.20.0...0.20.1) (2026-11-21)


### Bug Fixes

* **PS-73:** the chat-manager answers an identical repeat from the run's record ([f4e5544](https://github.com/fzaidi-dai/RAG_Wright/commit/f4e554470936b7eafa8b0b27d954fc7f4e86426a))

## [0.20.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.19.1...0.20.0) (2026-11-20)


### Features

* **PS-72:** rules and grading on every tier, the chat-manager included ([6e02375](https://github.com/fzaidi-dai/RAG_Wright/commit/6e02375838d4c15a01b6f36c8718fd2032757912))

## [0.19.1](https://github.com/fzaidi-dai/RAG_Wright/compare/0.19.0...0.19.1) (2026-11-20)


### Miscellaneous Chores

* release 0.19.1, shipping the harness guide for a product consuming the tier ([e9ac706](https://github.com/fzaidi-dai/RAG_Wright/commit/e9ac706b7e387d45aa3dbd5a1df608d5f4fdfdce))

## [0.19.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.18.0...0.19.0) (2026-11-14)


### Features

* **HD-10:** routing=None turns the harness's decision model off (ADR-0146) ([55b05ef](https://github.com/fzaidi-dai/RAG_Wright/commit/55b05ef19fc58e59ac5c62013694c6c18e3b93ce))
* **HD-4:** the harness's routing decider asks the decision model, cached per run (ADR-0146) ([d06171b](https://github.com/fzaidi-dai/RAG_Wright/commit/d06171b15b01b03d97283a75b95c951b9122ac10))
* **HD-5:** the chat-manager's turn is routed by the decision model (ADR-0146) ([a1d5e6e](https://github.com/fzaidi-dai/RAG_Wright/commit/a1d5e6ed37deac5c1e2ee10b3886d0179e23192f))
* **HD-6:** a delegated message that stands on its own is handed over verbatim (ADR-0146) ([84eb87e](https://github.com/fzaidi-dai/RAG_Wright/commit/84eb87ec7d673cd835f88f8c805ded093282ee04))
* **HD-7:** the orchestrator's workers are chosen by the decision model, with fast paths (ADR-0146) ([650fa11](https://github.com/fzaidi-dai/RAG_Wright/commit/650fa119ec2b3660e28485b992a7e766a012bd2e))
* **HD-9:** the router's chosen tool is forced where the model is measured to honour it; the decision model is the harness's own (ADR-0146) ([00abda6](https://github.com/fzaidi-dai/RAG_Wright/commit/00abda6c6a52d1e9e8552d5ffd6ef989520715a5))

## [0.18.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.17.3...0.18.0) (2026-11-13)


### ⚠ BREAKING CHANGES

* **PS-48i:** RecordTheDecisions no longer takes worker_names=; it was stored and never read (a decision's options come from the product's declared DecisionPoints). Drop the argument.
* **PS-48d:** rag_wright.harness.guessed_an_identifier is removed. Use guessed_identifiers({"<tool>": "<id argument>"}) as the rule's detect.

### Features

* **PS-48e:** the run recorder is the harness's own; grading tests onto the fabric fixture ([3d80813](https://github.com/fzaidi-dai/RAG_Wright/commit/3d808130807974bd9bd1e922171d49e8fe9a995f))
* **PS-48h:** the harness's eval instruments are the engine's: harness.faults and harness.preflight ([e6e7d8f](https://github.com/fzaidi-dai/RAG_Wright/commit/e6e7d8ff0a4354478384bba9ae98343c4f7d4ba7))
* **PS-48i:** the harness's public surface carries what a product's code uses; worker_names is removed ([6492e13](https://github.com/fzaidi-dai/RAG_Wright/commit/6492e131504c22fd49c6320c2299cbb8317240ae))


### Bug Fixes

* **PS-48a:** harness tests onto the fabric fixture; a skill deepagents would skip is refused ([8332cff](https://github.com/fzaidi-dai/RAG_Wright/commit/8332cff980b820b84597bec67b4db4337f3e85dc))
* **PS-48b:** harness model and error tests onto the fabric fixture; a retried failure is never explained ([a30655d](https://github.com/fzaidi-dai/RAG_Wright/commit/a30655dbc2f28d84cc3f4364cc33397aac3ffdb4))
* **PS-48c:** harness run and view tests onto the fabric fixture; a given model reaches every tier ([b243100](https://github.com/fzaidi-dai/RAG_Wright/commit/b24310088b20893207c6ee390dcd1bf50dc7065e))
* **PS-48d:** harness decision and rule tests onto the fabric fixture; the id detector takes the product's arguments ([b17983b](https://github.com/fzaidi-dai/RAG_Wright/commit/b17983bde0887d233b293c531241369a59c30d27))
* **PS-48f:** harness seen and memory tests onto the fabric fixture; a result's counts decide its emptiness ([daf1812](https://github.com/fzaidi-dai/RAG_Wright/commit/daf18126b8835944efadaa94da990eb81be0c4dc))
* **PS-48g1:** harness worker, tier, batching, dispatch and agent tests onto the fabric fixture; a passed model loses the catch-all subagent ([a1f9f23](https://github.com/fzaidi-dai/RAG_Wright/commit/a1f9f23aaa013122ace8903de392c0785936ac01))
* **PS-48g2:** harness filesystem, interpreter and withhold tests onto the fabric fixture; the orchestrator can read its own skills ([87ec265](https://github.com/fzaidi-dai/RAG_Wright/commit/87ec265389e11c9ed89a6ecc7607d47ff7909843))

## [0.17.3](https://github.com/fzaidi-dai/RAG_Wright/compare/0.17.2...0.17.3) (2026-11-12)


### Bug Fixes

* **PS-67:** ArcadeDB 26.11.1, so a vector index is not rebuilt on every start ([626967f](https://github.com/fzaidi-dai/RAG_Wright/commit/626967fd017cd077f14247ca61a7d3d20f7d9b04))
* **PS-68:** quote every KG filter field, so `text` is not a function on ArcadeDB 26.11.1 ([0d362e8](https://github.com/fzaidi-dai/RAG_Wright/commit/0d362e87b04a731d467c0177f2490cb48b629f7d))

## [0.17.2](https://github.com/fzaidi-dai/RAG_Wright/compare/0.17.1...0.17.2) (2026-11-11)


### Bug Fixes

* **PS-64:** a float is written and compared as a double, so an unchanged DOUBLE settles ([a337890](https://github.com/fzaidi-dai/RAG_Wright/commit/a33789085bb6623890b26fb0e361ed01bb8d5e0b))
* **PS-65:** one loaded BGE model per process, shared with its one lock ([676d0a5](https://github.com/fzaidi-dai/RAG_Wright/commit/676d0a512ecd4494e8fff2e5f5266958b0a1f2d9))

## [0.17.1](https://github.com/fzaidi-dai/RAG_Wright/compare/0.17.0...0.17.1) (2026-11-07)


### Bug Fixes

* **PS-63:** the default record writer keeps one edge per type and endpoints (G8) ([e77ca91](https://github.com/fzaidi-dai/RAG_Wright/commit/e77ca9151e8cd5a425237f30ada721349eac7bb0))

## [0.17.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.16.1...0.17.0) (2026-11-05)


### Features

* **PS-61:** the default segmenter is on pack_sdk, so a pack can wrap it ([bbb179d](https://github.com/fzaidi-dai/RAG_Wright/commit/bbb179d64e5fc905ada2ddc57367cdd2cc2ca5b6))
* **PS-62:** a record table's rows that reach no unit are reported, never silent ([632fefb](https://github.com/fzaidi-dai/RAG_Wright/commit/632fefb390e11014a0dcb4cdd16956697a92ea58))


### Bug Fixes

* **PS-60:** a table over the chunk cap keeps every row's span and TableRow ([acd9ce5](https://github.com/fzaidi-dai/RAG_Wright/commit/acd9ce5917de1daac6ac47ea0a09ca975fcdf556))

## [0.16.1](https://github.com/fzaidi-dai/RAG_Wright/compare/0.16.0...0.16.1) (2026-11-01)


### Bug Fixes

* **PS-57:** a retried write no longer loses a document's clauses; the conflict budget is configurable ([5d209d7](https://github.com/fzaidi-dai/RAG_Wright/commit/5d209d7eb1ab4bad93cd7026e81e79d9b6852fe5))
* **PS-58:** a record writer reports the count that landed ([a7c384c](https://github.com/fzaidi-dai/RAG_Wright/commit/a7c384cfab59832f9714bac9996f91a29340ed71))
* **PS-59:** the store's client keeps keep-alive connections, one session per thread ([f644ba3](https://github.com/fzaidi-dai/RAG_Wright/commit/f644ba3f3f37f12102037405b9a58567098358b3))

## [0.16.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.15.0...0.16.0) (2026-10-28)


### Features

* **PS-54:** a Contains where value matches a substring of a text field in the store ([e00b9e2](https://github.com/fzaidi-dai/RAG_Wright/commit/e00b9e271f7185cf5c15a0312d2e76c7c1eb68c6))


### Bug Fixes

* **PS-55:** only the BGE models run on Metal, one call at a time per process ([1cb1c90](https://github.com/fzaidi-dai/RAG_Wright/commit/1cb1c90ccc1d5e93421806c26862ab97d503bb72))
* **PS-56:** the BGE reranker scores again on transformers 5 ([d06ec1b](https://github.com/fzaidi-dai/RAG_Wright/commit/d06ec1b97ad4ae457a232ba9f1bb5e89b033513b))

## [0.15.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.14.1...0.15.0) (2026-10-28)


### Features

* **PS-51:** building-a-product-frontend draws the shell and ships its scaffold ([a16df0e](https://github.com/fzaidi-dai/RAG_Wright/commit/a16df0e8903cd43bf639ec3e2be11ae2bb242b08))


### Bug Fixes

* **PS-52:** a workspace builds one embedder however many threads use it first ([8e1617c](https://github.com/fzaidi-dai/RAG_Wright/commit/8e1617cee110fd909634b818ae2b6850d26a5a53))
* **PS-53:** KG calls refuse a type or field name that is not an identifier ([12e55fa](https://github.com/fzaidi-dai/RAG_Wright/commit/12e55fa58739d22a3e01ee6187c7efd2a932cb27))

## [0.14.1](https://github.com/fzaidi-dai/RAG_Wright/compare/0.14.0...0.14.1) (2026-10-28)


### Bug Fixes

* **PS-49:** a retried ArcadeDB write conflict no longer prints as an error ([32f649f](https://github.com/fzaidi-dai/RAG_Wright/commit/32f649f94ac1b864ee5b22460d3ef401dabbbf6a))
* **PS-50:** ensure_pack_schema declares a property a pack gains on an existing type ([c27cf40](https://github.com/fzaidi-dai/RAG_Wright/commit/c27cf40dba2512f809ba1ff06affc58d7f25f45f))

## [0.14.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.13.0...0.14.0) (2026-10-17)


### Features

* **LGI-1:** each document is ingested through a LangGraph graph of the stages ([24c15df](https://github.com/fzaidi-dai/RAG_Wright/commit/24c15dfc692b463382f18b183c551127e7092c0c))
* **LGI-2:** the whole ingest run is one LangGraph graph ([e38e9c8](https://github.com/fzaidi-dai/RAG_Wright/commit/e38e9c8733fb0bcb4da51e71e3e7093fbde4b9c3))
* **LGI-3:** an interrupted ingest resumes from its last finished stage ([9970189](https://github.com/fzaidi-dai/RAG_Wright/commit/9970189d6d5759dc4a1eeaccb35d734cc05e886e))

## [0.13.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.12.0...0.13.0) (2026-10-15)


### Features

* **PS-35:** migrate a pre-0.2.0 database's Span fields through rag_wright.api ([856f956](https://github.com/fzaidi-dai/RAG_Wright/commit/856f956f674c731d170878d44ec3fef980a10ba9))
* **PS-44:** range filters on any number of KG fields, evaluated in the store (TexWright ER-1) ([cc62c49](https://github.com/fzaidi-dai/RAG_Wright/commit/cc62c49000161567869d46127bb158db16106c28))
* **PS-45:** a public hybrid span search on rag_wright.api (engine gap G24) ([4aa802f](https://github.com/fzaidi-dai/RAG_Wright/commit/4aa802fdc6cf12a3c732aa7a41e4de6240dd05da))
* **PS-47:** find cached parses holding text a VLM invented for a blank page ([ff92d81](https://github.com/fzaidi-dai/RAG_Wright/commit/ff92d81956590002418ef50f41dee54e0b0b6ef8))


### Bug Fixes

* **PS-46:** a page with no ink is blank, never escalated to the VLM (TexWright 2026-10-15) ([fc633a8](https://github.com/fzaidi-dai/RAG_Wright/commit/fc633a84aa52a89de5b79d90b50d80f7d622d792))

## [0.12.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.11.0...0.12.0) (2026-10-15)


### Features

* **PS-43:** worker_spec(definition=), the harness design reference, and the harness source cleared of its originating product's vocabulary ([c19ff4d](https://github.com/fzaidi-dai/RAG_Wright/commit/c19ff4da006611383c6a7bca07ba633e345b44d8))

## [0.11.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.10.0...0.11.0) (2026-10-15)


### Features

* **PS-40:** ship the product-building skills (specifying, backend, front end) and correct the product-starter templates for 0.10.0 ([68ec002](https://github.com/fzaidi-dai/RAG_Wright/commit/68ec002ba566da31ea09dc24e7e959fcb6515eb0))

## [0.10.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.9.0...0.10.0) (2026-10-13)


### Features

* **PS-32:** adopt the agent harness substrate as rag_wright.harness, the third public tier (ADR-0139) ([c265c8a](https://github.com/fzaidi-dai/RAG_Wright/commit/c265c8ad352ac939496e0c20dee82bb2d6da341a))
* **PS-39:** an embedder on rag_wright.api (WorkspaceHandle.embedder, query_embedder) for a product seam that may not import pack_sdk ([4158640](https://github.com/fzaidi-dai/RAG_Wright/commit/4158640f456cb512a2dcf6b99db83aeb6f6e2c0f))

## [0.9.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.8.0...0.9.0) (2026-10-13)


### Features

* **PS-36:** agent_chat_model, an agent's chat model from a model profile, metered and traced ([f1af92a](https://github.com/fzaidi-dai/RAG_Wright/commit/f1af92a848c2de7dd02cf1d99ce61cd3df8d20d9))
* **PS-37:** drop_workspace and temporary_workspace, so a product removes the databases it creates ([44c0c78](https://github.com/fzaidi-dai/RAG_Wright/commit/44c0c78b0b8dd02724920391a564f3cda006c41c))
* **PS-38:** close the public-surface gaps a new product hits (G12, G14, G22, G23) and require ARCADEDB_PORT ([0d0c1f1](https://github.com/fzaidi-dai/RAG_Wright/commit/0d0c1f16b95bc763dec348a59965de2e8b4a22c9))

## [0.8.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.7.0...0.8.0) (2026-10-12)


### Features

* **EV-1:** aevaluate_ingestion for a web backend, with progress and a JSON-ready result ([7e6377a](https://github.com/fzaidi-dai/RAG_Wright/commit/7e6377a8994764c11f08dcf8cdb47633e6f4660c))
* **EV-2:** gold-set and report contracts, and gold import from CSV, XLSX and JSONL ([4e72d36](https://github.com/fzaidi-dai/RAG_Wright/commit/4e72d368a24045df2a09f0fc3a221c15985cbf73))
* **EV-3a:** classification and candidate-then-choose scorers, with parity on saved engine outputs ([977f9a8](https://github.com/fzaidi-dai/RAG_Wright/commit/977f9a8aa59b932d4cc1325bb93ffc6edf4b36a1))
* **EV-3b:** retrieval and relational scorers, with parity on the ACORD bar and the EDGAR graph leg ([b27b86f](https://github.com/fzaidi-dai/RAG_Wright/commit/b27b86f90d79c68f173f1842b99201a73e634870))
* **EV-3c:** extraction and judgment scorers, with parity on party extraction, ContractNLI and the semantic judge ([f1fc319](https://github.com/fzaidi-dai/RAG_Wright/commit/f1fc31973dd1d65d20d07578d7d41d6b6e91565f))
* **EV-3d:** generation and ingestion scorers; all eight scorer kinds done ([b082938](https://github.com/fzaidi-dai/RAG_Wright/commit/b082938db3bc42d81584840d63bc79f0a0ec1d65))
* **EV-4:** the eval runner (arun_eval, run_eval, rescore_eval) ([a1c0512](https://github.com/fzaidi-dai/RAG_Wright/commit/a1c0512b24fdef245869c854494b42ab8040e5b3))
* **EV-5:** the optional Langfuse backend; model calls nest under their eval item ([fbbc729](https://github.com/fzaidi-dai/RAG_Wright/commit/fbbc72911733392837bae52ac105ab80d2a922a2))
* **PS-27:** a missing database is created visibly, or refused with create=False ([2e404f2](https://github.com/fzaidi-dai/RAG_Wright/commit/2e404f2bd44bacf278c2314e6ccf412e72b336c9))
* **PS-31:** rag_wright.api.pdf_page_count, a locked PDF page count for products ([bf83f57](https://github.com/fzaidi-dai/RAG_Wright/commit/bf83f57905f8c9480c2f7890633b7ba3e474cd09))


### Bug Fixes

* **PS-24:** async model calls work on every event loop in a process (ADR-0135) ([ebd72b2](https://github.com/fzaidi-dai/RAG_Wright/commit/ebd72b2b8b962e20dadb48158d2fb429430038e3))
* **PS-26:** spreadsheet tables are glued back across blank rows, so no record is read as a header (ADR-0136) ([d0f31ac](https://github.com/fzaidi-dai/RAG_Wright/commit/d0f31ac7628a9aabd079630f18fc86a8da617cfb))
* **PS-28:** a generated answer states the evidence's support, and "none" is an abstention (ADR-0137) ([cb98642](https://github.com/fzaidi-dai/RAG_Wright/commit/cb9864236d076aea7bf31e09cab18a8eb4575dc2))
* **PS-29:** PDF parses run one at a time and the engine reaches pdfium through one locked door (ADR-0138) ([f7a17ad](https://github.com/fzaidi-dai/RAG_Wright/commit/f7a17ad7645d0bd269f955e51059a431ce5bad17))

## [0.7.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.6.0...0.7.0) (2026-10-11)


### Features

* **PS-20:** the model server cold-starts from a Modal GPU memory snapshot behind a public-route gate (ADR-0132) ([1305237](https://github.com/fzaidi-dai/RAG_Wright/commit/13052378c57f31d126d281cda49c614ca9e7207b))
* **PS-22:** the model-call deadline follows the configured timeout; a profile caps thinking models' structured output (ADR-0133) ([d327813](https://github.com/fzaidi-dai/RAG_Wright/commit/d3278130aaae10e7af3c326e503612337e7336cb))

## [0.6.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.5.1...0.6.0) (2026-10-10)


### ⚠ BREAKING CHANGES

* **PS-21:** a self-hosted server call or deploy with VLLM_API_KEY (or the profile's api_key_env) unset now raises instead of using the default key "rw-vllm-dev-key".

### Bug Fixes

* **PS-21:** no default model-server key; concurrency ceiling, status and clearer errors (ADR-0131) ([a73a4fd](https://github.com/fzaidi-dai/RAG_Wright/commit/a73a4fd9595a9f8d70d95d393147ba10a1f1718b))

## [0.5.1](https://github.com/fzaidi-dai/RAG_Wright/compare/0.5.0...0.5.1) (2026-10-10)


### Bug Fixes

* **PS-19:** a runnable model-server example for products; async Modal URL lookup ([35cd80f](https://github.com/fzaidi-dai/RAG_Wright/commit/35cd80f003453dfbb648df020a03ffe85ef64826))

## [0.5.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.4.0...0.5.0) (2026-10-10)


### Features

* **PS-19:** deploy the self-hosted model server from the engine and use it like any model ([5cd4d22](https://github.com/fzaidi-dai/RAG_Wright/commit/5cd4d22b6e684052b2d75162df32078fdf1cf2e6))


### Bug Fixes

* **PS-18:** scikit-learn floor 1.9.1 for the shipped heads; Laya temperatures recorded (ADR-0129) ([2350de4](https://github.com/fzaidi-dai/RAG_Wright/commit/2350de44a877bd74ad4e920c39a1557d43a0f2c8))

## [0.4.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.3.1...0.4.0) (2026-10-09)


### ⚠ BREAKING CHANGES

* **PS-17:** rag_wright.pack_sdk.DEFAULT_GENERAL is removed (name the model you want instead), and the legacy tag-parse extractor no longer runs a Gemma list pass by default (set RAG_INGEST_LIST_MODEL to keep one).

### Features

* **PS-13:** document metadata on IngestSource ([cf2372d](https://github.com/fzaidi-dai/RAG_Wright/commit/cf2372d6ed9ecde761b823d322f7944a221f59d5))
* **PS-14:** every role-based model call honours the workspace's EngineConfig.models ([a2d086a](https://github.com/fzaidi-dai/RAG_Wright/commit/a2d086a30026146fd78e068c647c12a3a2bd3c69))
* **PS-16:** a workspace's configuration change takes effect without a restart ([d5f0bcd](https://github.com/fzaidi-dai/RAG_Wright/commit/d5f0bcd5f3dc6a88634caf4a64d6728078a22752))
* **PS-R4:** unit-labelling eval in evaluate_ingestion ([2d33a31](https://github.com/fzaidi-dai/RAG_Wright/commit/2d33a3178a220b18c5c745d6f30168e1240a2abc))


### Code Refactoring

* **PS-17:** no Gemma default anywhere ([427fac0](https://github.com/fzaidi-dai/RAG_Wright/commit/427fac0f88b1772c2bb3fbbe47f1ec09f4f16d15))

## [0.3.1](https://github.com/fzaidi-dai/RAG_Wright/compare/0.3.0...0.3.1) (2026-10-09)


### Bug Fixes

* **PS-10:** the release build ships the engine skills ([c505ba6](https://github.com/fzaidi-dai/RAG_Wright/commit/c505ba609826976bd1ff4744e56737207bf1d0ba))

## [0.3.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.2.1...0.3.0) (2026-10-09)


### ⚠ BREAKING CHANGES

* **PS-R5c:** `ModelRole.OKF_ENRICHMENT` (and the `RAG_MODEL_OKF_ENRICHMENT` env override) is removed, and the reference pack no longer offers `okf_compile` / `okf_navigate`.

### Features

* **PS-10:** ship the engine skills in the wheel ([e6dd835](https://github.com/fzaidi-dai/RAG_Wright/commit/e6dd835415d35b38e4d8f3a123a1b8ba15cbeb9f))
* **PS-1:** export ModelRole from rag_wright.api (G17) ([a27aae1](https://github.com/fzaidi-dai/RAG_Wright/commit/a27aae1fe4738331c23f9cc0418c21a16f8adab7))
* **PS-2:** parse and ingest document bytes (G16) ([809e227](https://github.com/fzaidi-dai/RAG_Wright/commit/809e2270027d707639dac9878b682788ab4ceb9f))
* **PS-3:** export metering and trace correlation (G18) ([868a18c](https://github.com/fzaidi-dai/RAG_Wright/commit/868a18c6e0458531202ffad5f4e135c9e2506ad2))
* **PS-4:** export answer generation and relevance judgment (G19) ([aa741f6](https://github.com/fzaidi-dai/RAG_Wright/commit/aa741f6149652c00b37ebb81289311ef77c90e79))
* **PS-5:** one models root for every classifier; publish and fetch reference weights (G20) ([0f549bf](https://github.com/fzaidi-dai/RAG_Wright/commit/0f549bf6ec1e3e152eae15826044818197b82ba6))
* **PS-6:** KG count, delete and update primitives and key_range on kg_read (G21) ([f36b081](https://github.com/fzaidi-dai/RAG_Wright/commit/f36b081957eeed4a1dc12976df627049cc713927))
* **PS-7:** pack_store accessor for pack store extensions (G15) ([4fe4a36](https://github.com/fzaidi-dai/RAG_Wright/commit/4fe4a36eb8dae91097725b7bba87823c6f659167))
* **PS-8b:** the rag_wright.pack_sdk tier; generic helpers made public; StoreConfig.from_env() ([6405943](https://github.com/fzaidi-dai/RAG_Wright/commit/64059432dde24f0f603bc1b28379b5414ebce5d9))
* **PS-R3:** unit_representative hook; the reference pack labels provisions by an operative-span vote ([bbd9250](https://github.com/fzaidi-dai/RAG_Wright/commit/bbd925090cef7d950b8c5a60218ce3d6f4056bf7))
* **PS-R5b:** domain-neutral chunking prompts and entity rules; build_ingestion(chunk_discoverer=) ([66b7a6d](https://github.com/fzaidi-dai/RAG_Wright/commit/66b7a6d3bedc2f845c01355644013431f30ddab7))


### Bug Fixes

* **PS-R1:** unpin Qwen3.8-27b OpenRouter routing (ADR-0125) ([3c45c1f](https://github.com/fzaidi-dai/RAG_Wright/commit/3c45c1f2aa48562e63a0997a228ba720e231fd79))
* **PS-R2:** a failed graph extraction keeps the document's clauses (graph partial) ([bfa2b43](https://github.com/fzaidi-dai/RAG_Wright/commit/bfa2b43c29a72ab94509cbb13736609f32adb883))
* **PS-R5a:** domain vocabulary out of the generic engine's public surface ([61ef9fe](https://github.com/fzaidi-dai/RAG_Wright/commit/61ef9fe1f0016c1535287defb908b54972d7ddf9))


### Code Refactoring

* **PS-R5c:** retire the OKF code (ADR-0127) ([2470e2e](https://github.com/fzaidi-dai/RAG_Wright/commit/2470e2e0528bee2d0f032a74f274974ae0a7dd46))

## [0.2.1](https://github.com/fzaidi-dai/RAG_Wright/compare/0.2.0...0.2.1) (2026-10-08)


### Bug Fixes

* **reference:** the product owns its capabilities; the reference seam registers its own ([2fe1140](https://github.com/fzaidi-dai/RAG_Wright/commit/2fe114085e84c3b71ab00f3f126c68bd81086554))

## [0.2.0](https://github.com/fzaidi-dai/RAG_Wright/compare/0.1.0...0.2.0) (2026-10-07)


### ⚠ BREAKING CHANGES

* **api:** rag_wright.api.id_source is removed; use ComplianceStore.policy_of_requirement or document_of. Recorded in docs/specs/ingestion-hooks/ing8-breaking-changes.md (API cleanup after ING-8).
* **ING-8e:** ArcadeDBStore.contract_by_id / all_contracts / clauses_in_contract / clause_positions / write_clause_exception_links / clear_property_graph / property_graph_counts / clause_property_values moved to ContractKGStore; ensure_compliance_schema / all_requirements / requirement_sources / ingested_citations moved to ComplianceStore; spans_by_contract -> spans_by_document, all_spans_by_contract -> all_spans_by_document; the CLAUSE_TYPE / PROPVALUE_TYPE / PROPERTY_EDGE_TYPE / CONTRACT_TYPE / IS_EXCEPTION_TO_EDGE_TYPE / REQUIREMENT_TYPE constants left rag_wright.store.arcadedb. Table in docs/specs/ingestion-hooks/ing8-breaking-changes.md (ING-8e).
* **ING-8d:** EngineOptions(ingest=IngestOptions(classify_concurrency=..., ...)) -> EngineOptions(packs={"contracts": ContractIngestOptions(...)}); IngestOptions.list_model / clause_samples removed. SpanRecord / stored Span fields renamed (document_id, primary_tag, tags; parent_okf_path removed); span_hybrid_search(function=) -> primary_tag=; span rows carry the new keys. Existing databases must be migrated with scripts/migrate_span_fields.py before ensure_schema / open_workspace accepts them. Full table in docs/specs/ingestion-hooks/ing8-breaking-changes.md (ING-8d).
* **ING-8c:** the reference-pack modules moved with no shims (e.g. rag_wright.spans.boundary -> rag_wright.packs.contracts.spans.boundary, rag_wright.subgraphs.contract_ingestion_pipeline -> rag_wright.packs.contracts.subgraphs.contract_ingestion_pipeline, rag_wright.reference.pack -> per-pack pack.py, rag_wright.mcp.* -> packs.<pack>.mcp.*). Manifest impl_refs changed: republish ARD JSON. The full old -> new table is in docs/specs/ingestion-hooks/ing8-breaking-changes.md (ING-8c).
* **ING-8b:** CANONICAL_CAPABILITY_SLUGS, manifests._SPECS, store.arcadedb's contract edge constants and ArcadeDBStore.clause_kg_counts / clear_clause_kg / mark_span_properties_ambiguous moved or were replaced; ExtractionResult.clause_facts removed; build_graph_extraction requires extractors. See docs/specs/ingestion-hooks/ing8-breaking-changes.md.
* **ING-8a:** EngineConfig.pack=None and ArcadeDBStore.from_env/from_config without pack_ttl no longer create the contract schema (Clause, PropertyValue, Contract, typed edges); document-scope validation needs Document nodes. Migration: pass pack_ttl=reference_pack_ttl() or call ensure_pack_schema(reference_pack_ttl()); see docs/specs/ingestion-hooks/ing8-breaking-changes.md.

### Features

* **ING-1:** ingestion hook contracts (ADR-0124) ([ab1c914](https://github.com/fzaidi-dai/RAG_Wright/commit/ab1c9146e4183deebb41bc250cd90cf489610e4a))
* **ING-2:** docling-layout default segmenter (ADR-0124) ([ddb3e92](https://github.com/fzaidi-dai/RAG_Wright/commit/ddb3e92a9552f991b8a07a7a202256c5f5e5298e))
* **ING-3:** structural unit grouper + Span.kind (ADR-0124) ([a8ca3eb](https://github.com/fzaidi-dai/RAG_Wright/commit/a8ca3eb887935c43de91b2302d54a8983a2d479d))
* **ING-4a:** spreadsheet content — hidden sheets, compact tables, record-per-row units (ADR-0124) ([4ee4b99](https://github.com/fzaidi-dai/RAG_Wright/commit/4ee4b999aba8a7686b1a6468024a8cd72e560327))
* **ING-4b:** public build_ingestion builder, tuning, packaged eval (ADR-0124) ([86a26ab](https://github.com/fzaidi-dai/RAG_Wright/commit/86a26aba2bd813fc6abad30f390fd90955930853))
* **ING-4c:** contract pipeline on the shared ingestion stages; VISION_OCR on the product LLM (ADR-0124) ([4e2e7c4](https://github.com/fzaidi-dai/RAG_Wright/commit/4e2e7c46a7ad23c81854b71ada3d964fa582df74))
* **ING-6b:** PDF attachments as child documents; empty documents ingest (ADR-0124) ([430225d](https://github.com/fzaidi-dai/RAG_Wright/commit/430225d6a02b6d33ebd549c98014098b802181d8))
* **ING-6:** embedded files as linked child documents (ADR-0124) ([892aa2e](https://github.com/fzaidi-dai/RAG_Wright/commit/892aa2ed0a761d78d11eadada9c76e607460ac38))
* **ING-7:** generic table-rows primitive (ADR-0124) ([81fc411](https://github.com/fzaidi-dai/RAG_Wright/commit/81fc411ef018d816bdf14614092d6a1c540e5ca6))
* **ING-8a:** neutral default schema; packs ensure their own (ADR-0124) ([740890e](https://github.com/fzaidi-dai/RAG_Wright/commit/740890e4f27e3e17d937e536b241f771950b836c))
* **ING-9, ING-9b:** judge and residual property values on the decision model (ADR-0040) ([88e7d9d](https://github.com/fzaidi-dai/RAG_Wright/commit/88e7d9d8e594c18d022e301cbffac271177fa8b2))


### Bug Fixes

* **ING-4d:** structural provision-boundary prompt for Jev; clause-cache position key (ADR-0122, ADR-0124) ([7012757](https://github.com/fzaidi-dai/RAG_Wright/commit/7012757a89a2869f0043846c3f0abf03af010ee8))
* **ING-5:** retry ArcadeDB write conflicts; rigorous doc audit + building-an-ingestion-capability skill ([b5da176](https://github.com/fzaidi-dai/RAG_Wright/commit/b5da176e499a35975bd27d59a37cf1c8705f9066))
* **parse:** reuse docling converter per thread instead of per document ([038abb8](https://github.com/fzaidi-dai/RAG_Wright/commit/038abb8321f1941185f73adb7e450377b4e547c3))


### Code Refactoring

* **api:** drop id_source; export the pack-authoring helpers (closes G5) ([8dea782](https://github.com/fzaidi-dai/RAG_Wright/commit/8dea782556aad7afeca4bef98fd7e45b51c22633))
* **ING-8b:** no generic module imports the reference pack (ADR-0124) ([ca5eeac](https://github.com/fzaidi-dai/RAG_Wright/commit/ca5eeacc436e457a45b5923c5128874d803bcd9d))
* **ING-8c:** move the reference pack into rag_wright.packs (ADR-0124) ([923a640](https://github.com/fzaidi-dai/RAG_Wright/commit/923a6408f376555d1dab5c8a80919b4adc1c4ab3))
* **ING-8d:** generic option and span field names (ADR-0124) ([1adfc87](https://github.com/fzaidi-dai/RAG_Wright/commit/1adfc87))
* **ING-8e:** the generic store names no domain type (ADR-0124) ([c91fba8](https://github.com/fzaidi-dai/RAG_Wright/commit/c91fba8511d37a81aa44897d8127113c0250119e))

## [0.1.0] — 2026-10-06

Initial release — a domain-retargetable, open-core engine for hybrid retrieval + knowledge-graph RAG. Parses
documents, chunks and embeds them, runs hybrid (dense + sparse) search with reranking, extracts a knowledge graph
with resolved entities, and answers cited, abstention-willing questions — with domain knowledge in an ontology
pack, not in code.

### Added

- **Public API — `rag_wright.api`** (the whole surface a product uses):
  - typed config (`EngineConfig`, `StoreConfig`, `EngineOptions`, `IngestOptions`) and
    `open_workspace(config, corpus=…) -> WorkspaceHandle`;
  - capability invokers: `ainvoke_subgraph`, `invoke_model`, `ainvoke_model`;
  - knowledge-graph access: `kg_read`, `kg_write`, `kg_edges`, `entities_by_name`, `span_positions`;
  - documents: `parse_document`, `aparse_document`, `source_document`; id/format helpers `document_of`, `id_source`,
    `decode_bbox`;
  - usage accounting: `measure_usage` (+ `UsageTotals`, `ModelUsage`);
  - capability registration: `register_capability`, `load_reference_pack`, `reference_pack`;
  - discovery: `capability_index` (flat listing) and **`discover(task, resources=ws)`** — embedding-ranked
    capability selection for an agent planning over the engine.
- **Capability runtime (ARD).** Capabilities are registered under a manifest with an adapter-free `impl_ref` and
  invoked by name with zero engine edits; the catalog ships **empty** and is developer-registered (ADR-0117/0118).
- **One store, two seams.** A single ArcadeDB database holds both the hybrid retrieval index and the knowledge
  graph; a model-profile seam selects models by role (OpenRouter by default, self-hosted vLLM supported).
- **Ontology-driven knowledge (ADR-0066).** Closed vocabularies, KG schema, SHACL constraints and mappings live in
  a `.ttl` pack — a new domain is a pack, not a fork.
- **Reference pack.** A runnable contract/compliance worked example (opt-in via `load_reference_pack()`, 36
  capabilities) that doubles as a template for authoring your own domain.
- **Documentation.** Concepts, architecture, installation, configuration, a runnable quickstart
  (`examples/quickstart.py`), the reference-pack guide, a domain-adaptation guide (ontology authoring, KG
  construction, entity resolution, authoring capabilities, classification & decision models), and a generated API
  reference.
- **Packaging.** `uv build`-ready and PyPI-publishable; ships `py.typed`; optional spaCy NER via the `[ner]` extra
  (the model is a runtime download, not a packaged dependency); MIT licensed.

### Notes

- **Alpha**, Python 3.12. The engine is domain-neutral and depends one-way from any product (Product → Engine). The
  bundled contract/compliance pack is a **reference example, not the product**; restrictively-licensed evaluation
  corpora (CUAD/ACORD) are not shipped.

[0.1.0]: https://github.com/fzaidi-dai/RAG_Wright/releases/tag/0.1.0

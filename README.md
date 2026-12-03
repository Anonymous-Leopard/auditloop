# Auditloop

Auditloop is a tool for a preliminary, first-party ethics review of an AI system.

1. A panel of LLM domain experts (and, optionally, human experts) analyses a scenario you provide.
2. An Orchestrator agent consolidates their concerns into ethical flags, mapped to the seven requirements of the EU High-Level Expert Group's Ethics Guidelines for Trustworthy AI.
3. A named reviewer then decides at three gates:
   - **Severity gate:** rate each flag, with a written reason.
   - **Path gate:** curate the remediation paths the agents propose.
   - **Manuscript gate:** accept the recommendations manuscript, or return it for revision.

Every input, model call and decision is written to a provenance record, which you can download as JSON and as a PDF.

This repository and its live site accompany a manuscript under anonymous review.

## Trying it

### Without an API key: the demo
On the live site, press **Load demo** at the top of the setup page, then **Start review**.
- **What it fills in:** a fictional example case, three context documents about it (a policy and contract extract, a model card, interview notes), and a panel of three LLM experts and one human expert with detailed mandates. It also turns on **Demo mode**.
- **A ready-made example for a live run.** These inputs are detailed enough to run for real: untick Demo mode and add your key.
- **No model is called and nothing is billed.** The answers are prewritten examples about the fictional case.
- **Example severities.** At the severity gate, example severities and reasons are filled in for you. Change any of them, save, and carry on through the paths and the manuscript.
- **Everything else works as in a live run:** every gate, the provenance record and the PDF. The run is marked as a demo.

### With your own OpenAI API key: a live run
1. Create a key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys). The key needs access to **gpt-5**, which the Orchestrator, Path Generation and Recommendations agents always use (with high reasoning), and to any model you choose for the experts.
2. Configure the review and paste the key into **Your OpenAI API key** in section 5.
3. Press **Start review**. The key is checked straight away, and a key that cannot be used is reported before anything runs.

The model usage is billed to your OpenAI account. The cost depends on the size of the panel and on how many times you send work back to the agents.

### What happens to your key
- **Memory only.** It is sent to the site over HTTPS and kept only in the server's memory, for your run alone.
- **Never recorded.** It is never written to disk, the logs, the run page or the provenance record. Anything shaped like a key in an error message is masked.
- **Dropped promptly.** It is deleted when the run completes or fails, and in any case 24 hours after the run starts.
- **No exported traces.** Agent traces are not sent to any OpenAI dashboard.

If you would rather not paste a key into a shared site, run Auditloop on your own machine, or deploy your own copy (both below).

## Good to know
- **The first visit may take a minute.** The site runs on free hosting, which sleeps after about 15 minutes without visitors and wakes on the next visit.
- **A closed tab does not lose your run.** While a run is unfinished, the server stays awake for up to 24 hours.
- **Download your records.** Runs are held in memory and on the server's temporary disk, so they are lost when the server restarts. When you finish, download `provenance.json` and `report.pdf` from the run page's sidebar.
- **Run pages are open to anyone with the link.** Do not upload confidential documents.
- **Upload limit.** Uploads are limited to 25 MB in total.

## Running it locally
Use Python 3.10 or newer.

```bash
pip install -r requirements.txt
python -m web_framework_expanded.app        # then open http://127.0.0.1:5000
```

For live runs, enter a key on the setup page, or put `OPENAI_API_KEY=...` in `web_framework_expanded/.env`.

Or with Docker:

```bash
docker build -t auditloop .
docker run -p 7860:7860 auditloop           # then open http://127.0.0.1:7860
```

## Deploying your own copy
The `Dockerfile` runs anywhere that runs containers. On Render, for example:
1. Create a **Web Service** from this repository.
2. Choose the **Docker** language and any instance type.
3. If you add `OPENAI_API_KEY` as an environment variable, the setup page uses it whenever the key field is left blank. Do this only on a private copy, because everyone who uses that copy spends from that key.

## Tests
These need no key and make no API calls:

```bash
python -m web_framework_expanded.tests.test_mock_e2e   # the full workflow, as a demo run
python -m web_framework_expanded.tests.test_rag        # document search (local index)
python -m web_framework_expanded.tests.test_hosted     # how the key is handled
```

`tests/test_live_e2e.py` runs a real end-to-end review. It needs a key, and its model usage is billed to that key's account.

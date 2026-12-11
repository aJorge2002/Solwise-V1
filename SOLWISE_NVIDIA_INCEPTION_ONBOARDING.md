# Solwise — NVIDIA Inception product registration (recovery record)

Created 2026-12-06. Not part of the code; do not commit. If the portal loses the form, rebuild it from this file.

## Company
- Company: Solwise (code name in repo: Gambit). Founder: Adrian Jorge. Website: https://solwise.org
- Program: NVIDIA Inception (membership only; not a partner, certification, investment or endorsement)

## Form fields (initial, minimal submission)
| Field | Value |
|---|---|
| Product/Service Name | Solwise |
| Webpage | https://solwise.org |
| Type | Software / SaaS (closest option) |
| Development Stage | **Shipping**: public site sells agency plans ($49 / $97 / $197 a month, 14-day trial) and the app runs in production on solwise.org |
| GPU/DPU accelerated at runtime | **Not Accelerated** (CPU Docker container on AWS Lightsail; no GPU code) |
| Uses NVIDIA technologies now | **No** (no NVIDIA/CUDA/TensorRT/NIM reference in code, deps or deploy files) |
| Considering NVIDIA technologies | Yes |
| Logo | Skip on first submit. Later: `C:\Users\ajorg\Downloads\Solwise Blue Geometric Logo.png` (2172x724, 405 KB, transparent; founder-chosen 2026-12-06) |
| Brand color | `#0749E8` (blue measured from that logo). Site CSS uses #1D4ED8 / #2563EB / #1D5BD8 |

### Product description (427 chars; limit 200–500)
Solwise is an all-in-one AI-powered business platform, originally built as an AI business analytics consultant. It brings together lead generation, sales outreach, CRM, AI agents and receptionists, booking, automation, invoicing and evidence-checked financial analytics. Our goal is to accelerate business development, lower the barriers to entrepreneurship, and give anyone the resources to start, manage, and grow a business.

### Technical details (892 chars; limit 1000)
Solwise is a Python (Flask) application deployed in Docker on AWS behind Cloudflare. A deterministic financial engine turns uploaded P&L, sales, stock and aging reports into verified metrics; large language models (open-weight models on Groq, OpenAI, Anthropic Claude) only interpret calculated figures, and AI claims are checked against cited sources. Lead discovery uses Google Places and OpenStreetMap; AI agents draft outreach and replies behind human approval. Messaging uses Twilio, Amazon SES and Retell AI voice; payments use Stripe; sign-in uses Supabase. Roadmap: retrieval-augmented generation over shared business context, predictive lead and revenue models, mathematical optimization, agent evaluation and guardrails. We plan to evaluate NVIDIA NIM and Nemotron models, NeMo Guardrails, Evaluator, Agent Toolkit and Retriever, and RAPIDS and cuOpt for analytics and optimization.

### NVIDIA technologies considered — batch 1 (initial submit, Tier 1)
Nemotron 3 (or the closest Nemotron entry), Llama3 8B Instruct NIM, NeMo Guardrails, NeMo Evaluator, NeMo Agent Toolkit, NeMo Retriever, RAPIDS, cuOpt

### Later batches (only after the record is confirmed saved)
- Batch 2 (Tier 2): cuDF, cuML, cuGraph, cuVS, Llama3 70B Instruct NIM, LLM llama Nemotron, NeMo Framework, NeMo Curator, NeMo Data Designer, TensorRT-LLM, Triton Inference Server, NVIDIA Dynamo, Riva, Nemotron Speech, NVIDIA PyTorch
- Batch 3 (Tier 3): NeMo Customizer, NeMo RL, NeMo Gym, NeMo AutoModel, TensorRT Model Optimizer, CUDA Toolkit, cuRAND, NGC, DGX Cloud, AI Workbench, Container Toolkit, GPU Operator, Nsight Systems, PyG container, Merlin
- Left out (Tier 4, speculative or no fit now): Omniverse, Isaac, Cosmos, DeepStream, Metropolis, Jetson/JetPack, DOCA/BlueField, Morpheus, CUDA-Q, cuQuantum, PhysicsNeMo, Audio2Face, ACE, Maxine, video effects, low-level math libs (cuBLAS, cuSOLVER*, cuSPARSE*, cuFFT, cuTENSOR, CCCL), TensorFlow-TensorRT, Nsight Aftermath

### Non-NVIDIA technologies
Initial: PyTorch (considered). Later maybe: ONNX Runtime, K8s. Omit: JAX, OpenVino, TensorFlow, WinML, DirectML, OpenCL, OpenGL, DirectX, OAI Triton.

### Workloads
Initial: Agentic AI / Generative AI; Data Science. Later (if apt): MLOps, Trustworthy AI / Cybersecurity, Data Center / Cloud. Not selected: Content Creation, Simulation, Edge, Computer Vision (not current).

### Industries
Initial: Consumer Internet; Retail / CPG; AEC (contractors, trades, HVAC). Later: Restaurant / Quick-Service (site targets restaurants and cafes). Financial Services not selected (not a target market).

## Verified stack (code + public privacy page, 2026-12-06)
Python 3.13, Flask 3.1.3, Waitress, SQLite (per-module stores), Docker on AWS Lightsail, Cloudflare tunnel/DNS, Supabase Auth, Groq (openai/gpt-oss-20b/120b), OpenAI, Anthropic Claude (SDK 2.13), Google Places + Gmail + Calendar, OpenStreetMap/Overpass, Twilio, Amazon SES/S3/SNS, Retell AI, Stripe, Calendly, Tesseract OCR (optional), pytest (418 test files, ~7300 tests).

## Capabilities
- Live: lead finder with sourced research briefs and scoring; outreach drafting + Gmail sending with approval; CRM (agencies, clients, contacts, pipelines, deals); automations; AI agents with approval; website chat, forms, booking; Twilio texts/calls, missed-call text-back; Retell AI receptionist; SES email; Stripe invoices and retainers; results reports; deterministic financial analysis of uploaded reports with AI interpretation; white label; client phone web app.
- In development: agent skills (multi-turn replies, deal moves) on branch `feat/agent-skills`, not released; Google app verification for Gmail/Calendar scopes pending.
- Not built (roadmap only): RAG/knowledge graph, predictive ML, optimization, Monte Carlo, model training, any self-hosted inference, edge, vision.

## FOUNDER DECISION 2026-12-06: select ALL (overrides the batching above)
Founder asked for every technology from the earlier research plus all potential workloads and industries, in one go.
- NVIDIA considered (portal names): Llama3 70B Instruct NIM, Llama3 8B Instruct NIM, NeMo Framework, Nemotron 3, LLM llama Nemotron, Nemotron 3 Nano Omni, NeMo Agent Toolkit, NeMo Retriever, NeMo Guardrails, NeMo Evaluator, NVIDIA NeMo Customizer, NeMo Curator, NeMo RL, NeMo Skills, NeMo AutoModel, NeMo Data Designer, NeMo Gym, LLM Deepseek, RAPIDS, cuDF, cuML, cuGraph, cuVS, cuOpt, CUDA Toolkit, cuRAND, cuBLAS, cuSOLVER, cuSOLVERDx, cuSOLVERMp, cuSPARSE, cuSPARSELt, cuFFT, CCCL-CUDA Core Compute Library, cuTENSOR, TensorRT, TensorRT-LLM, TensorRT Edge-LLM, TensorRT Model Optimizer, TensorRT-ONNX Runtime, Torch-TensorRT, TensorFlow-TensorRT, NVIDIA Dynamo, Triton Inference Server, NVIDIA AI Enterprise, NVIDIA AI Workbench, NGC, DGX Cloud, NVIDIA Container Toolkit, GPU Operator, NCCL, cuDNN, DCGM, GPUDirect Storage, Riva, AI For Media, Audio Effects Microservice, Audio Effects SDK, Audio2Face, Video Effects SDK, Video Effects Microservice, NVIDIA ACE for Enterprise, Maxine, Nemotron Speech, NVIDIA PyTorch, PyTorch Geometric(PyG) Container, Merlin, Merlin NVTabular, Nsight Compute, Nsight Copilot, Nsight Deep Learning Designer, Nsight Operator, Nsight Cloud, Nsight Python, Nsight Systems, Nsight Perf SDK for AI, Nsight Aftermath, Morpheus, DOCA, JetPack SDK, Jetson, BlueField DPU, Omniverse Kit, Omniverse Replicator, OpenUSD Exchange SDK, DeepStream SDK, Metropolis, Isaac Sim, Isaac ROS, Cosmos, CUDA Q, cuQuantum, CUDA Q Algorithms, CUDA QX, PhysicsNeMo, PhysicsNeMo Curator
- Non-NVIDIA: PyTorch, ONNX Runtime, JAX, K8s, OAI Triton, OpenVino, TensorFlow, WinML
- Workloads: Agentic AI / Generative AI, Data Science, MLOps, Trustworthy AI / Cybersecurity, Data Center / Cloud, Content Creation / Rendering, Simulation / Modeling / Design, Developer Tools & Techniques, Edge Computing, Computer Vision / Video Analytics
- Industries: Consumer Internet, Retail / CPG, AEC, Restaurant / Quick-Service, Media & Entertainment, Financial Services, Automotive / Transportation, Manufacturing, Academia / Education, Healthcare & Life Sciences, Agriculture, Telecommunications, Cloud Services

## Submission log
- 2026-12-06 first attempt: page 1 filled with batch 1; Next re-rendered page 1; founder stopped it. Nothing submitted.
- 2026-12-06 restart with the full selection above.

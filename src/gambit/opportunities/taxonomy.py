"""One registry of the words Discover uses: fields of science, skills and methods, opportunity types, levels, statuses and
filters. Every page, filter, search and match reads these; nothing else keeps its own list.

A *field* is a discipline (computational biology). A *skill* is something a person can do or use, of one kind: a language
(Python), a framework (PyTorch), a lab technique (CRISPR), a computational method (molecular dynamics) or a data method
(statistics). The names follow common usage; ``near`` lists neighbouring fields used only to suggest a wider search, never to
widen one silently. Fields are close to the OECD Fields of R&D and OpenAlex names, so they can be mapped later."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

TERM_KINDS = ("discipline", "language", "framework", "lab", "computational", "data")
KIND_WORDS = {"language": "Programming", "framework": "Software", "lab": "Lab techniques",
              "computational": "Computational methods", "data": "Data and math"}


@dataclass(frozen=True)
class Term:
    key: str
    label: str
    kind: str
    phrases: tuple[str, ...]
    near: tuple[str, ...] = ()
    exact: bool = False   # match the phrase with its capitals ("R", "Go"), because the plain word means something else


def _t(kind: str, key: str, label: str, phrases: str = "", near: str = "", exact: bool = False) -> Term:
    return Term(key, label, kind, tuple(p.strip() for p in (phrases or label).split("|")), tuple(near.split()), exact)


TERMS: tuple[Term, ...] = (
    _t("discipline", "computational_biology", "Computational biology", "computational biolog*|computational genomics|computational life science*|quantitative biology", "bioinformatics systems_biology genomics machine_learning"),
    _t("discipline", "bioinformatics", "Bioinformatics", "bioinformatic*|biomedical informatics|translational informatics", "computational_biology genomics statistics"),
    _t("discipline", "genomics", "Genomics", "genomic*|transcriptomic*|epigenomic*|metagenomic*", "genetics bioinformatics computational_biology"),
    _t("discipline", "genetics", "Genetics", "genetics|geneticist*|genetic disease*|gene therap*", "genomics molecular_biology"),
    _t("discipline", "molecular_biology", "Molecular and cell biology", "molecular biolog*|cell biolog*|cellular biolog*", "biochemistry genetics"),
    _t("discipline", "systems_biology", "Systems and synthetic biology", "systems biolog*|synthetic biolog*", "computational_biology molecular_biology"),
    _t("discipline", "structural_biology", "Structural biology and protein engineering", "structural biolog*|protein structure*|protein design|protein engineering", "biochemistry computational_biology"),
    _t("discipline", "neuroscience", "Neuroscience", "neuroscien*|neurobiolog*|neurolog*|neurodegenerat*|Alzheimer*|dementia*|Parkinson*|epilep*|stroke|autism|multiple sclerosis|amyotrophic lateral sclerosis|brain|neurotechnolog*|neurophysiolog*|neural recording*|neural interface*|BRAIN Initiative|spinal cord|neural circuit*", "computational_neuroscience molecular_biology"),
    _t("discipline", "computational_neuroscience", "Computational neuroscience", "computational neuroscien*|neural decoding|brain-computer interface*|brain computer interface*", "neuroscience machine_learning"),
    _t("discipline", "immunology", "Immunology", "immunolog*|immuno-oncology|immunotherap*|immune|immunity|autoimmun*|lupus|rheumatoid arthritis|allerg*|asthma|transplantation|transplant tolerance|inflammatory disease*|vaccine*", "molecular_biology microbiology"),
    _t("discipline", "microbiology", "Microbiology and infectious disease", "microbiolog*|virolog*|infectious disease*|bacteriolog*|HIV|HIV/AIDS|tuberculosis|malaria|influenza|COVID-19|SARS-CoV-2|sepsis|hepatitis|antimicrobial*|antibiotic*|microbiome*|pathogen*|vaccine*", "immunology molecular_biology"),
    _t("discipline", "biochemistry", "Biochemistry", "biochemi*|biophysic*", "chemistry structural_biology molecular_biology"),
    _t("discipline", "pharmacology", "Pharmacology and drug discovery", "pharmacolog*|drug discovery|drug development|drug repurposing|drug repositioning|pharmaceutical science*|medicinal chemi*|therapeutics discovery", "chemistry biochemistry toxicology"),
    _t("discipline", "toxicology", "Toxicology", "toxicolog*|environmental health science*", "pharmacology biochemistry"),
    _t("discipline", "biomedical_engineering", "Biomedical engineering", "biomedical engineer*|bioengineer*|medical device*|medtech|neuroengineer*", "molecular_biology electrical_engineering"),
    _t("discipline", "biotechnology", "Biotechnology", "biotechnology|bioprocess*|biomanufactur*|cell therap*", "molecular_biology biomedical_engineering"),
    _t("discipline", "clinical_research", "Clinical research", "clinical research|clinical trial*|clinical development|clinical operations|clinical scien*", "epidemiology pharmacology"),
    _t("discipline", "epidemiology", "Epidemiology and public health", "epidemiolog*|public health|population health", "statistics clinical_research"),
    _t("discipline", "physiology", "Physiology, aging and chronic disease", "physiolog*|cardiovascular|cardiolog*|heart disease*|diabet*|obesity|kidney|renal|metabolic disease*|hypertension|endocrin*|musculoskeletal|"
       "lung disease*|pulmonary|liver disease*|digestive disease*|sickle cell|arthritis|osteoporosis|sleep disorder*|aging|longevity", "molecular_biology clinical_research"),
    _t("discipline", "behavioral_science", "Psychology and mental health", "psycholog*|behavioral science*|behavioral research|mental health|mental illness*|psychiatr*|schizophrenia|substance use|addiction|suicide|cognitive science*|"
       "alcohol use", "neuroscience epidemiology"),
    _t("discipline", "social_science", "Social science", "sociolog*|economics|political science|social science*|anthropolog*|archaeolog*|linguistic*|science of science", "statistics behavioral_science"),
    _t("discipline", "stem_education", "Science education", "STEM education|science education|education research|undergraduate STEM|graduate STEM|STEM workforce|STEM learning", "social_science"),
    _t("discipline", "plant_animal_science", "Plant, animal and marine science", "plant biolog*|plant science*|plant genom*|agricultur*|animal health|veterinary|aquacultur*|fishery|fisheries|fish health|crop science*|marine mammal*|forestry|plant biotic",
       "environmental_science genetics"),
    _t("discipline", "aerospace", "Aerospace and space science", "aerospace|space science*|spacecraft|space technolog*|space exploration|heliophysic*|planetary science*|aeronautic*", "physics mechanical_engineering"),
    _t("discipline", "energy", "Energy", "energy research|nuclear energy|nuclear engineer*|fusion energy|batteries|battery|renewable energy|energy storage|energy technolog*", "materials_science chemical_engineering"),
    _t("discipline", "cancer", "Cancer research", "oncolog*|cancer|cancers|tumor biolog*|leukemia|lymphoma|myeloma|melanoma|glioblastoma|glioma|sarcoma", "immunology genomics"),
    _t("discipline", "chemistry", "Chemistry", "chemistry|chemist|chemists|organic synthesis|organic chemi*|synthetic chemi*|molecular simulation*|force field*", "biochemistry materials_science"),
    _t("discipline", "materials_science", "Materials science", "materials science|materials research|materials chemistry|advanced materials|nanomaterial*|nanotechnolog*|polymer*|thin film*", "chemistry physics"),
    _t("discipline", "physics", "Physics", "physics|physicist*|quantum information|quantum computing|quantum science*|quantum technolog*|quantum sens*|quantum system*|quantum material*|quantum virtual|quantum network*|quantum mechanic*|quantum leap|quantum research|qubits|qubit science|qubit collaborat*|superconducting qubit*|spin qubit*|astrophysic*|astronom*", "mathematics materials_science"),
    _t("discipline", "mathematics", "Mathematics", "applied mathematic*|mathematical science*|mathematical biolog*|mathematics", "statistics physics"),
    _t("discipline", "statistics", "Statistics", "statistician*|biostatistic*|statistical science*|statistical genetics", "mathematics machine_learning"),
    _t("discipline", "machine_learning", "AI and machine learning", "machine learning|artificial intelligence|deep learning|AI research*|foundation model*|AI/ML|ML/AI", "computer_science statistics"),
    _t("discipline", "computer_science", "Computer science", "computer science|software engineer*|computing research|cyberinfrastructure|quantum computing|advanced computing|information science*|cybersecurity", "machine_learning"),
    _t("discipline", "robotics", "Robotics", "robotic*", "computer_science mechanical_engineering"),
    _t("discipline", "electrical_engineering", "Electrical engineering", "electrical engineer*|electronics engineer*|electronics technician*|power electronics|firmware|embedded systems|microfabrication|signal processing", "robotics physics"),
    _t("discipline", "mechanical_engineering", "Mechanical and civil engineering", "mechanical engineer*|mechatronic*|civil engineer*|structural engineer*|manufacturing engineer*|advanced manufacturing", "robotics materials_science"),
    _t("discipline", "chemical_engineering", "Chemical engineering", "chemical engineer*|process engineer*", "chemistry biotechnology"),
    _t("discipline", "environmental_science", "Environmental science", "environmental science*|environmental research|climate change|climate science|climate research|ecolog*|ecosystem*|biodiversity|conservation biolog*|environment testing|environmental testing|environmental laborator*|environmental sampl*|water quality|air quality", "earth_science"),
    _t("discipline", "earth_science", "Earth sciences", "earth science*|geoscien*|geolog*|oceanograph*|ocean|oceans|marine science*|antarctic|arctic|polar research|polar science*|hydrolog*|seismolog*|glaci*|paleo*|atmospheric science*", "environmental_science"),
    _t("language", "python", "Python"), _t("language", "r", "R", "R", exact=True),
    _t("language", "sas", "SAS", "SAS", exact=True), _t("language", "sql", "SQL"), _t("language", "cpp", "C++", "C++|C/C++"), _t("language", "java", "Java", "Java", exact=True),
    _t("language", "julia", "Julia", "Julia", exact=True), _t("language", "matlab", "MATLAB"),
    _t("language", "rust", "Rust", "Rust", exact=True), _t("language", "javascript", "JavaScript", "JavaScript|TypeScript"),
    _t("language", "bash", "Shell scripting", "Bash|shell script*"),
    _t("framework", "pytorch", "PyTorch"), _t("framework", "tensorflow", "TensorFlow"), _t("framework", "jax", "JAX", "JAX", exact=True),
    _t("framework", "scikit_learn", "scikit-learn", "scikit-learn|sklearn"), _t("framework", "pandas", "pandas and NumPy", "pandas|NumPy"),
    _t("framework", "nextflow", "Nextflow or Snakemake", "Nextflow|Snakemake"), _t("framework", "cloud", "Cloud computing", "AWS|GCP|Azure|cloud computing"),
    _t("framework", "docker", "Docker or Kubernetes", "Docker|Kubernetes"), _t("framework", "git", "Git", "Git|GitHub"),
    _t("framework", "seurat", "Seurat or Scanpy", "Seurat|Scanpy|Bioconductor"),
    _t("data", "statistics_skill", "Statistical analysis", "statistical analys*|statistical model*|biostatistical method*|statistical method*"),
    _t("data", "data_analysis", "Data analysis", "data analys*|analyzing data|analyze data"), _t("data", "data_visualization", "Data visualization", "data visuali*"),
    _t("data", "linear_algebra", "Linear algebra"), _t("data", "calculus", "Calculus"), _t("data", "probability", "Probability", "probability|bayesian|stochastic process*"),
    _t("data", "optimization", "Optimization methods", "convex optimization|numerical optimization|mathematical optimization|bayesian optimization"),
    _t("computational", "ml_methods", "Machine learning", "machine learning|deep learning|neural network*"),
    _t("computational", "llm", "Language models", "language model*|LLM|LLMs|natural language processing|NLP"),
    _t("computational", "computer_vision", "Computer vision and image analysis", "computer vision|image analys*|image processing"),
    _t("computational", "molecular_dynamics", "Molecular dynamics", "molecular dynamics|free energy perturbation"),
    _t("computational", "docking", "Structure prediction and docking", "molecular docking|structure prediction|AlphaFold|virtual screening"),
    _t("computational", "cheminformatics", "Cheminformatics", "cheminformatic*|RDKit"), _t("computational", "hpc", "High performance computing", "high performance computing|high-performance computing|HPC|Slurm"),
    _t("lab", "lab_automation", "Lab automation", "lab automation|laboratory automation|automated lab*|liquid handl*|liquid-handl*|self-driving lab*|autonomous lab*"),
    _t("lab", "single_cell", "Single-cell sequencing", "single-cell|single cell|scRNA-seq"), _t("lab", "rna_seq", "RNA sequencing", "RNA-seq|RNAseq|RNA sequencing|bulk RNA"),
    _t("lab", "ngs", "Next generation sequencing", "next generation sequencing|next-generation sequencing|NGS|whole genome sequencing|library prep*"),
    _t("lab", "crispr", "CRISPR and gene editing", "CRISPR|gene editing|genome editing"), _t("lab", "pcr", "PCR", "PCR|qPCR|ddPCR|RT-PCR"),
    _t("lab", "cell_culture", "Cell culture", "cell culture|tissue culture|iPSC*"), _t("lab", "flow_cytometry", "Flow cytometry", "flow cytometry|FACS"),
    _t("lab", "mass_spec", "Mass spectrometry", "mass spectromet*|LC-MS*|LC/MS*|GC-MS*"), _t("lab", "proteomics", "Proteomics", "proteomic*"),
    _t("lab", "chromatography", "HPLC and chromatography", "chromatograph*|HPLC|UPLC|UHPLC"), _t("lab", "nmr", "NMR", "NMR|nuclear magnetic resonance"), _t("lab", "xrd", "X-ray diffraction", "X-ray diffraction|XRD|X-ray crystallograph*"),
    _t("lab", "histology", "Histology", "histolog*|histopatholog*|immunohistochem*|IHC"), _t("lab", "gmp", "GMP and GLP", "GMP|cGMP|GLP|good manufacturing practice*|good laboratory practice*"),
    _t("lab", "good_clinical_practice", "Good clinical practice", "good clinical practice*|GCP|ICH-GCP|ICH/GCP|ICH GCP"), _t("lab", "western_blot", "Protein assays", "western blot*|ELISA|ELISAs|immunoassay*"),
    _t("lab", "protein_purification", "Protein purification", "protein purification|protein expression|chromatography"),
    _t("lab", "microscopy", "Microscopy", "microscopy|cryo-EM|confocal"), _t("lab", "cloning", "Molecular cloning", "molecular cloning|cloning|plasmid*"),
    _t("lab", "in_vivo", "Animal studies", "in vivo|animal model*|mouse model*"), _t("lab", "electrophysiology", "Electrophysiology", "electrophysiolog*|patch clamp"),
)
BY_KEY = {t.key: t for t in TERMS}
# The phrases that mean the whole of a term. Any other phrase of it says less, so a search for "heart disease" or "cryo-EM" keeps to
# the postings that say so (science audit 2, N10). A term that is not here has only names for one thing.
_WHOLE = {
    "mass_spec": "mass spectromet*", "chemistry": "chemistry|chemist|chemists",
    "bioinformatics": "bioinformatic*|biomedical informatics", "genomics": "genomic*", "genetics": "genetics|geneticist*", "molecular_biology": "molecular biolog*|cell biolog*|cellular biolog*",
    "neuroscience": "neuroscien*|neurobiolog*|neurophysiolog*|brain|BRAIN Initiative", "computational_neuroscience": "computational neuroscien*", "immunology": "immunolog*|immune|immunity", "microbiology": "microbiolog*|bacteriolog*",
    "biochemistry": "biochemi*", "pharmacology": "pharmacolog*|pharmaceutical science*", "toxicology": "toxicolog*", "biomedical_engineering": "biomedical engineer*|bioengineer*", "biotechnology": "biotechnology",
    "clinical_research": "clinical research|clinical development|clinical operations|clinical scien*", "epidemiology": "epidemiolog*|public health|population health", "physiology": "physiolog*", "behavioral_science": "psycholog*|behavioral science*|behavioral research",
    "social_science": "social science*", "stem_education": "STEM education|science education|STEM learning", "plant_animal_science": "", "aerospace": "aerospace|aeronautic*", "energy": "energy research|energy technolog*", "cancer": "oncolog*|cancer|cancers|tumor biolog*",
    "chemistry": "chemistry|chemist|chemists", "materials_science": "materials science|materials research|materials chemistry|advanced materials", "physics": "physics|physicist*", "mathematics": "applied mathematic*|mathematical science*|mathematics",
    "statistics": "statistician*|statistical science*", "machine_learning": "machine learning|artificial intelligence|deep learning|AI research*|AI/ML|ML/AI", "computer_science": "computer science|computing research|information science*", "robotics": "robotic*",
    "electrical_engineering": "electrical engineer*", "mechanical_engineering": "mechanical engineer*", "chemical_engineering": "chemical engineer*", "environmental_science": "environmental science*|environmental research|ecolog*",
    "earth_science": "earth science*|geoscien*", "systems_biology": "", "structural_biology": "", "computational_biology": "computational biolog*|computational life science*|quantitative biology",
    "cloud": "cloud computing", "microscopy": "microscopy", "chromatography": "chromatograph*", "cell_culture": "cell culture|tissue culture", "western_blot": "", "gmp": "", "ngs": "next generation sequencing|next-generation sequencing|NGS",
    "docking": "", "computer_vision": "computer vision|image analys*|image processing", "statistics_skill": "statistical analys*|statistical method*|statistical model*", "docker": "", "pandas": "", "nextflow": "", "seurat": "", "javascript": "", "electrophysiology": "electrophysiolog*",
    "histology": "histolog*|histopatholog*", "in_vivo": "in vivo", "crispr": "CRISPR|gene editing|genome editing", "probability": "probability", "lab_automation": "lab automation|laboratory automation|automated lab*", "optimization": "", "protein_purification": "protein purification",
}
# Phrases narrower than their term that are names for the same thing: a search for one finds the others.
_ALIKE = tuple(frozenset(group.split("|")) for group in (
    "Alzheimer*|dementia*", "cardiovascular|cardiolog*|heart disease*", "kidney|renal", "lung disease*|pulmonary", "diabet*", "HIV|HIV/AIDS", "microbiome*|metagenomic*", "antimicrobial*|antibiotic*", "immunotherap*|immuno-oncology",
    "allerg*|asthma", "drug discovery|drug development|therapeutics discovery", "drug repurposing|drug repositioning", "mental health|mental illness*|psychiatr*", "substance use|addiction|alcohol use", "brain-computer interface*|brain computer interface*|neural interface*",
    "neural recording*|neurotechnolog*", "quantum computing|qubits|qubit science|qubit collaborat*|superconducting qubit*|quantum information", "climate change|climate science|climate research", "ocean|oceans|oceanograph*|marine science*", "batteries|battery|energy storage", "biostatistic*|statistical genetics",
    "protein design|protein engineering", "structural biolog*|protein structure*", "polar research|polar science*|antarctic|arctic", "agricultur*|crop science*", "fishery|fisheries|aquacultur*|fish health", "animal health|veterinary", "COVID-19|SARS-CoV-2", "glioblastoma|glioma",
    "organic synthesis|organic chemi*|synthetic chemi*", "aging|longevity", "HPLC|UPLC|UHPLC", "ELISA|ELISAs|immunoassay*", "GMP|cGMP|good manufacturing practice*", "GLP|good laboratory practice*", "molecular docking|virtual screening", "structure prediction|AlphaFold", "Docker|Kubernetes", "Nextflow|Snakemake",
    "Seurat|Scanpy|Bioconductor", "clinical trial*", "medicinal chemi*", "environment testing|environmental testing|environmental laborator*", "thin film*", "nanomaterial*|nanotechnolog*", "renewable energy", "nuclear energy|nuclear engineer*", "arthritis|rheumatoid arthritis"))
# Subjects a posting accepts a degree in that are not a field to search by: plain "biology" is wider than any field above, and
# "engineering" is all of them. Read only from lines about degrees, and from what a person studied.
STUDIES: tuple[Term, ...] = (
    _t("study", "biology", "Biology", "biology|biological science*|biological studies"), _t("study", "life_science", "Life sciences", "life science*|bioscience*|biomedical science*|biomedical field*"),
    _t("study", "physical_science", "Physical sciences", "physical science*|natural science*"), _t("study", "engineering", "Engineering", "engineering"),
    _t("study", "any_science", "A science", "scientific discipline*|scientific field*|science field*|science-related|science related|field of science|scientific degree|the sciences|science degree|science discipline*|STEM field*|STEM discipline*|STEM"),
    _t("study", "health_science", "Health sciences", "health science*|nursing|pharmacy|kinesiology|health informatics|allied health|healthcare field*"),
    _t("study", "plain_statistics", "Statistics", "statistics"), _t("study", "food_science", "Food science", "food science*|food technolog*|food safety|nutrition*"),
    _t("study", "data_science", "Data science", "data science*|informatics|quantitative field*|quantitative discipline*|quantitative degree"), _t("study", "economics", "Economics", "economics|econometric*"),
    _t("study", "business", "Business", "business administration|business|finance|accounting|marketing|management"), _t("study", "pharmaceutics", "Pharmaceutics", "pharmaceutic*|pharmacokinetic*|pharmacometric*|pharmaceutical science*"),
    _t("study", "medical_technology", "Medical technology", "medical technolog*|medical laboratory|histotechn*|clinical laboratory"), _t("study", "general_mathematics", "Mathematics", "mathematics|math|maths"),
)
SUBJECTS = {**{t.key: t for t in TERMS if t.kind == "discipline"}, **{t.key: t for t in STUDIES}}
DISCIPLINES = tuple(t for t in TERMS if t.kind == "discipline")
SKILLS = tuple(t for t in TERMS if t.kind != "discipline")

TYPES = {"research_position": "Job", "internship": "Internship", "postdoc": "Postdoc", "fellowship": "Fellowship",
         "grant": "Grant", "training": "Training grant", "career_award": "Career award", "contract": "Research contract", "challenge": "Challenge or prize"}
FUNDING_TYPES = frozenset({"fellowship", "grant", "training", "career_award", "contract", "challenge"})
CAREERS = {"undergraduate": "Undergraduate student", "graduate": "Graduate student", "postdoctoral": "Postdoctoral",
           "entry": "Early career", "faculty": "Early-career faculty", "experienced": "Experienced", "lead": "Lead or director"}
APPLICANTS = {"individual": "A person", "university": "University or college", "nonprofit": "Nonprofit",
              "small_business": "Small business", "company": "Company", "government": "Government or tribe", "other": "Others, see the posting"}
WORK = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On site"}
STATUS = {"open": "Open", "unconfirmed": "Last known open", "forecast": "Forecast, not open yet", "closed": "Closed"}
DEGREES = {"none": "No finished degree", "associate": "Associate", "bachelors": "Bachelor's", "masters": "Master's", "phd": "PhD", "md": "MD or other professional doctorate"}
DEGREE_RANK = {"none": 0, "school": 0, "associate": 1, "bachelors": 2, "masters": 3, "phd": 4, "md": 4}   # "school": a posting that asks for a high school diploma
STATES = dict(zip("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR".split(),
    "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming|District of Columbia|Puerto Rico".split("|")))


@dataclass(frozen=True)
class Facet:
    """One filter. ``open`` ones show their choices at once; the others are folded."""
    key: str
    label: str
    values: dict[str, str]
    open: bool = False


FACETS: tuple[Facet, ...] = (
    Facet("type", "Opportunity type", TYPES, True),
    Facet("career", "Career level", CAREERS, True),
    Facet("applicant", "Who can apply", {k: v for k, v in APPLICANTS.items() if k != "other"}, True),   # "Others, see the posting" states nothing
    Facet("discipline", "Field", {t.key: t.label for t in DISCIPLINES}, True),
    Facet("skill", "Skills and methods", {t.key: t.label for t in SKILLS}),
    Facet("state", "Location", {**STATES, "intl": "Outside the US"}),
    Facet("work", "Work arrangement", WORK),
    Facet("status", "Status", {k: v for k, v in STATUS.items() if k != "closed"}),
)
FACET_BY_KEY = {f.key: f for f in FACETS}

# Short names people type for the agencies and NIH institutes a notice writes in full.
SHORT_NAMES = {
    "National Institutes of Health": "NIH", "National Science Foundation": "NSF", "NASA": "NASA National Aeronautics and Space Administration", "National Oceanic and Atmospheric Administration": "NOAA",
    "National Institute of Standards and Technology": "NIST", "Department of Energy": "DOE", "Department of Defense": "DOD", "Air Force Office of Scientific Research": "AFOSR", "Air Force Research Laboratory": "AFRL",
    "Office of Naval Research": "ONR", "Naval Research Laboratory": "NRL", "Food and Drug Administration": "FDA", "US Geological Survey": "USGS", "National Cancer Institute": "NCI",
    "National Institute of Allergy and Infectious Diseases": "NIAID", "National Institute of Mental Health": "NIMH", "National Institute on Aging": "NIA", "National Heart, Lung, and Blood Institute": "NHLBI",
    "National Institute of Diabetes and Digestive and Kidney Diseases": "NIDDK", "National Institute of Neurological Disorders and Stroke": "NINDS", "National Institute of General Medical Sciences": "NIGMS",
    "National Institute on Drug Abuse": "NIDA", "National Institute of Environmental Health Sciences": "NIEHS", "National Institute of Child Health and Human Development": "NICHD", "National Eye Institute": "NEI",
    "National Human Genome Research Institute": "NHGRI", "National Institute of Biomedical Imaging and Bioengineering": "NIBIB", "National Institute of Arthritis and Musculoskeletal and Skin Diseases": "NIAMS",
    "National Institute on Alcohol Abuse and Alcoholism": "NIAAA", "National Institute of Dental and Craniofacial Research": "NIDCR", "National Institute on Deafness and Other Communication Disorders": "NIDCD",
    "National Library of Medicine": "NLM", "National Center for Advancing Translational Sciences": "NCATS", "National Center for Complementary and Integrative Health": "NCCIH", "National Institute of Nursing Research": "NINR",
    "National Institute on Minority Health and Health Disparities": "NIMHD"}


@lru_cache(maxsize=None)
def pattern(term: Term) -> re.Pattern[str]:
    """Whole phrases only: "transcriptomics" never matches "omics", "R" never matches "R&D"."""
    parts = [_rule(p) for p in sorted(term.phrases, key=len, reverse=True)]
    return re.compile(r"(?<![\w&+/])(?<!\bnon-)(?<!\bnon )(?:" + "|".join(parts) + r")(?![\w+&]|\.\w)", 0 if term.exact else re.I)


# Words with a second meaning: (phrase, what must be in the same line, what must not be).
_SENSE: dict[str, tuple[tuple[str, str, str], ...]] = {
    "immunology": ((r"\ballergens?\b|\ballerg(?:y|ies|ic)\b", r"immun|asthma|patient|disease|clinical", r"\bfood allergens?\b|\ballergens? (?:testing|analysis)\b|\bexposure to\b"),),
    "epidemiology": ((r"\bpublic health\b", r"epidemiolog|research in public health|public health (?:research|science|surveillance|practice|training|program|intervention|department)|population", r"\bpublic health (?:need|importance|impact|significance|concern|burden|problem|relevance|priorit)"),),
    "cloud": ((r"\bGCP\b", r"\b(AWS|Azure|Google|cloud|Kubernetes|Docker|Terraform|BigQuery|S3|infrastructure)\b", r"\b(ICH|clinical)\b"),),
    "good_clinical_practice": ((r"\bGCP\b", "", r"\b(AWS|Azure|Google|cloud|Kubernetes|Docker|Terraform|BigQuery)\b"),),
    "r": ((r"\bR\b", "", r"C\.F\.R|\bR/R|\bR ?& ?D\b|\b(part|section|appendix|exhibit) R\b"),),
    "probability": ((r"\bprobability\b", r"statistic|theory|mathemat|algebra|calculus|stochastic|distribution|bayes|coursework", ""),),
    "single_cell": ((r"\bsingle[- ]cell\b", r"seq|RNA|transcriptom|ATAC|genom|omic|data|analy|atlas|multi", r"\bsingle[- ]cell (cloning|sorting|suspensions?|clones?)\b"),),
    "in_vivo": ((r"\bin vivo\b", "", r"\bin vivo\b.{0,60}\b(humans?|people|participants)\b|\b(humans?|participants)\b.{0,60}\bin vivo\b"),),
    "protein_purification": ((r"\bchromatography\b", r"protein|affinity|size[- ]exclusion|FPLC|[AÄ]KTA|antibod", ""),),
    # "the Spring ecosystem", "an open source ecosystem": only nature's own is a science
    "environmental_science": ((r"\becosystems?\b", r"ecolog|marine|ocean|coast|river|lake|wetland|watershed|forest|habitat|climate|conservation|biodivers|species|wildlife|soil|restoration|aquatic|terrestrial|arctic|environmental (?:science|change|research)|natural resource|fish", r"\b(?:software|developer|vendor|partner|innovation|open[- ]source|cloud|AI|data|startup|biotech) ecosystems?\b"),),
}
SENSE = {key: tuple(tuple(re.compile(x, re.I) if x else None for x in rule) for rule in rules) for key, rules in _SENSE.items()}


def names(term: Term, text: str) -> bool:
    """Whether a posting's line uses the term in this sense: "GCP" beside "clinical trial" is Good Clinical Practice, not Google
    Cloud. What a person types in the search box is read with ``pattern`` alone."""
    for phrase, near, never in SENSE.get(term.key, ()):
        if (near and not near.search(text)) or (never and never.search(text)):
            text = phrase.sub(" ", text)
    return bool(pattern(term).search(text))


def _rule(phrase: str) -> str:
    return re.escape(phrase).replace(r"\*", r"\w*").replace(r"\ ", r"[\s\u00a0]+")


def alike(term: Term, typed: str) -> tuple[str, ...]:
    """The registry's phrases for the narrow thing a person typed, or () when what they typed is the whole term or not one of its
    phrases: "heart disease" -> cardiovascular, cardiology, heart disease; "cancer" -> ()."""
    phrase = next((p for p in sorted(term.phrases, key=len, reverse=True) if re.fullmatch(_rule(p), typed.strip(), 0 if term.exact else re.I)), "")
    if not phrase or term.key not in _WHOLE or phrase in _WHOLE[term.key].split("|"):
        return ()
    group = next((g for g in _ALIKE if phrase in g), frozenset({phrase}))
    return tuple(p for p in term.phrases if p in group) or (phrase,)


@lru_cache(maxsize=2_000)
def says(key: str, typed: str) -> re.Pattern[str] | None:
    """What a posting must say to mention the narrow thing typed, or None when it is not one."""
    found = alike(BY_KEY[key], typed) if key in BY_KEY else ()
    return re.compile(r"(?<![\w&+/])(?:" + "|".join(_rule(p) for p in found) + r")(?![\w+&])", 0 if BY_KEY[key].exact else re.I) if found else None


def in_sentence(key: str) -> str:
    """A skill as it is written inside a sentence: "machine learning", but "Python" and "PCR"."""
    term = BY_KEY[key]
    return term.label if term.kind in ("language", "framework") or not term.label.split()[0][1:].islower() else term.label[0].lower() + term.label[1:]


def label(facet: str, value: str) -> str:
    return FACET_BY_KEY[facet].values.get(value, value)

"""Configuration constants for CP2PDF v2.0."""

SUPPORTED_EXTENSIONS = (
    '.cpp', '.cc', '.cxx', '.c', '.h', '.hpp',
    '.py', '.java', '.rs', '.go', '.js', '.ts', '.sh', '.txt',
    '.md', '.tex', '.pdf',
)

DOC_EXTENSIONS = ('.md', '.tex', '.pdf')

# Only map extensions to languages guaranteed to exist in standard TeX Live listings.
# Unsupported languages fall back to "" (plain monospace) so pdflatex never errors.
LANGUAGE_BY_EXT = {
    '.cpp': 'C++',
    '.cc': 'C++',
    '.cxx': 'C++',
    '.hpp': 'C++',
    '.h': 'C++',
    '.c': 'C',
    '.py': 'Python',
    '.java': 'Java',
    '.sh': 'bash',
    '.rs': '',
    '.go': '',
    '.js': '',
    '.ts': '',
    '.txt': '',
}

DEFAULT_EXCLUDES = {
    '.git',
    '.vscode',
    '.idea',
    '__pycache__',
    'node_modules',
    '.venv',
    'venv',
    'build',
    'dist',
    'cp2pdf',
    'CP_Template.pdf',
    'CP_Template.tex',
    'CP_Template_Code.pdf',
    'CP_Template_Code.tex',
    'CP_Template_Docs.pdf',
    'CP_Template_Docs.tex',
}

# Backward-compatible alias
HIDDEN_DIRS = DEFAULT_EXCLUDES

STRUCTURE_FILE = 'structure.json'
MASTER_TEX = 'master.tex'
FINAL_PDF = 'CP_Template.pdf'
BUILD_DIR = 'build'

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/opt/mr-guard \
    XDG_CACHE_HOME=/opt/cache

WORKDIR /opt/mr-guard

COPY requirements.txt .
RUN pip install -r requirements.txt

# tree-sitter-language-pack качает грамматики из интернета при первом обращении.
# Зашиваем их в образ, чтобы CI-раннер не зависел от доступа к GitHub.
# Список языков - те, где анализатор находит импорты/блоки; расширяйте при необходимости.
ARG LANGS="python javascript typescript tsx c cpp ruby go java rust php"
RUN python -c "import sys; from tree_sitter_language_pack import Pack; Pack.new().download(sys.argv[1].split())" "$LANGS" \
 && chmod -R a+rX /opt/cache

COPY config ./config
COPY core ./core
COPY database ./database

# Джоб запускается из каталога проекта GitLab; сам код живет в /opt/mr-guard
CMD ["python", "-m", "core.ci", "check"]

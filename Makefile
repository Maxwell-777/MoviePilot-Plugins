PYTHON ?= python3
PLUGIN ?= P115BatchShare

.PHONY: check validate test build-frontends package

check: validate test

validate:
	$(PYTHON) scripts/validate_repo.py

test:
	$(PYTHON) -m unittest discover -s tests -v

build-frontends:
	@for dir in frontend.v3/*; do \
		if [ -f "$$dir/package.json" ]; then \
			echo "==> Building $$dir"; \
			(cd "$$dir" && npm run build); \
		fi; \
	done

package: validate test
	$(PYTHON) scripts/package_release.py "$(PLUGIN)" --build-frontend

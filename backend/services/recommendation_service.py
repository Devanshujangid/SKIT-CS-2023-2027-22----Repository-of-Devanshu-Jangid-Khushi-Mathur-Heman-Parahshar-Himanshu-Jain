
import csv
import logging
import re
from pathlib import Path

import joblib

from database import get_db

try:
    import pandas as pd
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    SKLEARN_AVAILABLE = True
except ImportError:
    pd = None
    TfidfVectorizer = None
    cosine_similarity = None
    SKLEARN_AVAILABLE = False


logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = PROJECT_ROOT / "backend" / ".cache"
CACHE_PATH = CACHE_DIR / "coursera_tfidf.joblib"
DATASET_PATH = PROJECT_ROOT / "recommendation" / "data" / "Coursera.csv"

REQUIRED_COLUMNS = [
    "Course Name",
    "Course Description",
    "Skills",
    "University",
    "Difficulty Level",
    "Course Rating",
    "Course URL",
]

ADMIN_RESOURCE_COLUMNS = (
    "id,title,description,url,category,subject,tags,is_active"
)

SIMILARITY_THRESHOLD = 0.08

WORD_WEIGHT = 0.35
CHAR_WEIGHT = 0.40
TITLE_WEIGHT = 0.25

ACRONYM_BOOST = 0.72


class RecommendationService:

    def __init__(self):
        if not DATASET_PATH.is_file():
            raise FileNotFoundError(
                f"Recommendation dataset not found: {DATASET_PATH}"
            )

        self.courses = []
        self.admin_resources = []
        self.df = None
        self._resource_signature = None
        self.indexed_resources = []

        # Word-level TF-IDF
        self.word_tfidf = None
        self.word_matrix = None

        # Character-level TF-IDF
        self.char_tfidf = None
        self.char_matrix = None

        # Title-level TF-IDF
        self.title_tfidf = None
        self.title_matrix = None

        # Backward-compatible aliases
        self.tfidf = None
        self.tfidf_matrix = None

        self._load_coursera_dataset()
        self._refresh_index(self.admin_resources)

    def _load_coursera_dataset(self):
        """Load the existing Coursera dataset."""

        if SKLEARN_AVAILABLE:
            self.df = pd.read_csv(DATASET_PATH)

            missing = set(REQUIRED_COLUMNS) - set(self.df.columns)

            if missing:
                raise ValueError(
                    f"Coursera.csv is missing columns: {sorted(missing)}"
                )

            for _, row in self.df.iterrows():
                self.courses.append({
                    "id": None,
                    "course_name": str(row["Course Name"] or ""),
                    "description": str(
                        row["Course Description"]
                        if pd.notna(row["Course Description"])
                        else ""
                    ),
                    "skills": str(
                        row["Skills"]
                        if pd.notna(row["Skills"])
                        else ""
                    ),
                    "university": (
                        None if pd.isna(row["University"])
                        else str(row["University"])
                    ),
                    "difficulty_level": (
                        None if pd.isna(row["Difficulty Level"])
                        else str(row["Difficulty Level"])
                    ),
                    "course_rating": self._parse_rating(
                        row["Course Rating"]
                    ),
                    "course_url": (
                        None if pd.isna(row["Course URL"])
                        else str(row["Course URL"])
                    ),
                    "category": None,
                    "subject": None,
                    "source": "coursera",
                })

        else:
            with open(
                DATASET_PATH,
                mode="r",
                encoding="utf-8",
            ) as file:
                reader = csv.DictReader(file)

                for row in reader:
                    self.courses.append({
                        "id": None,
                        "course_name": row.get("Course Name", ""),
                        "description": row.get(
                            "Course Description", ""
                        ),
                        "skills": row.get("Skills", ""),
                        "university": row.get("University"),
                        "difficulty_level": row.get(
                            "Difficulty Level"
                        ),
                        "course_rating": self._parse_rating(
                            row.get("Course Rating")
                        ),
                        "course_url": row.get("Course URL"),
                        "category": None,
                        "subject": None,
                        "source": "coursera",
                    })

        logger.info(
            "Loaded %d Coursera resources",
            len(self.courses),
        )

    @staticmethod
    def _parse_rating(value):
        try:
            if value is None or str(value).strip() == "":
                return None

            return float(value)

        except (ValueError, TypeError):
            return None

    def _fetch_admin_resources(self):
        """Fetch active Admin resources from Supabase."""

        try:
            db = get_db()

            if db is None:
                logger.warning(
                    "Supabase is unavailable. Using Coursera resources only."
                )
                return []

            response = (
                db.table("learning_resources")
                .select(ADMIN_RESOURCE_COLUMNS)
                .eq("is_active", True)
                .execute()
            )

            resources = []

            for item in response.data or []:
                resources.append({
                    "id": str(item.get("id", "")),
                    "course_name": str(item.get("title") or ""),
                    "description": str(
                        item.get("description") or ""
                    ),
                    "skills": " ".join(
                        item.get("tags") or []
                    ),
                    "university": None,
                    "difficulty_level": None,
                    "course_rating": None,
                    "course_url": item.get("url"),
                    "category": item.get("category"),
                    "subject": item.get("subject"),
                    "source": "admin",
                })

            logger.info(
                "Fetched %d active Admin resources",
                len(resources),
            )

            return resources

        except Exception:
            logger.warning(
                "Unable to fetch Admin resources. "
                "Continuing with Coursera dataset.",
                exc_info=True,
            )
            return []

    @staticmethod
    def _build_features(resource):
        """Combine searchable resource fields."""

        return " ".join([
            str(resource.get("course_name") or ""),
            str(resource.get("description") or ""),
            str(resource.get("skills") or ""),
            str(resource.get("category") or ""),
            str(resource.get("subject") or ""),
        ]).strip()

    @staticmethod
    def _normalize_text(text):
        """Normalize text for consistent matching."""

        if not text:
            return ""

        return re.sub(
            r"[^a-z0-9]+",
            " ",
            str(text).lower(),
        ).strip()

    @classmethod
    def _matches_title_acronym(cls, query, title):
        """
        Match short queries against title acronyms.

        Examples:
            OS -> Operating Systems
            DBMS -> Database Management Systems
            CN -> Computer Networks
        """

        query_tokens = cls._normalize_text(query).split()

        if not query_tokens:
            return False

        words = re.findall(
            r"[a-z0-9]+",
            str(title).lower(),
        )

        ignored_words = {
            "a",
            "an",
            "and",
            "for",
            "in",
            "of",
            "the",
            "to",
            "with",
        }

        significant_words = [
            word for word in words
            if word not in ignored_words
        ]

        if len(significant_words) < 2:
            return False

        acronym_parts = []

        for word in significant_words:
            if word == "database":
                acronym_parts.append("db")
            else:
                acronym_parts.append(word[0])

        acronym = "".join(acronym_parts)

        return any(
            2 <= len(token) <= 6 and token == acronym
            for token in query_tokens
        )


    def _reset_index(self):
        """Reset all search indexes."""

        self.word_tfidf = None
        self.char_tfidf = None
        self.title_tfidf = None

        self.word_matrix = None
        self.char_matrix = None
        self.title_matrix = None

        self.tfidf = None
        self.tfidf_matrix = None

    def _refresh_index(self, admin_resources):
        """Build unified word, character and title search indexes."""

        resources = self.courses + admin_resources

        signature = tuple(
            (
                item.get("id"),
                item.get("course_name"),
                item.get("description"),
                item.get("skills"),
                item.get("course_url"),
                item.get("category"),
                item.get("subject"),
                item.get("source"),
            )
            for item in resources
        )

        if signature == self._resource_signature:
            return

        self.admin_resources = admin_resources
        self.indexed_resources = resources
        self._resource_signature = signature

        if not SKLEARN_AVAILABLE:
            self.df = None
            self._reset_index()
            return

        if not resources:
            self.df = None
            self._reset_index()
            return

        try:
            self.df = pd.DataFrame(resources)

            self.df["combined_features"] = (
                self.df.apply(
                    lambda row: self._build_features(
                        row.to_dict()
                    ),
                    axis=1,
                )
            )

            self.df["title_features"] = (
                self.df["course_name"]
                .fillna("")
                .astype(str)
            )

            # 1. Word-level TF-IDF
            self.word_tfidf = TfidfVectorizer(
                stop_words="english",
                ngram_range=(1, 2),
                max_features=10000,
                sublinear_tf=True,
            )

            self.word_matrix = self.word_tfidf.fit_transform(
                self.df["combined_features"]
            )

            # 2. Character-level TF-IDF
            self.char_tfidf = TfidfVectorizer(
                analyzer="char_wb",
                ngram_range=(2, 5),
                max_features=20000,
                sublinear_tf=True,
            )

            self.char_matrix = self.char_tfidf.fit_transform(
                self.df["combined_features"]
            )

            # 3. Title-focused TF-IDF
            self.title_tfidf = TfidfVectorizer(
                analyzer="char_wb",
                ngram_range=(2, 5),
                max_features=10000,
                sublinear_tf=True,
            )

            self.title_matrix = self.title_tfidf.fit_transform(
                self.df["title_features"]
            )

            # Preserve compatibility with old references.
            self.tfidf = self.word_tfidf
            self.tfidf_matrix = self.word_matrix

            logger.info(
                "Unified hybrid recommendation index refreshed: %d resources",
                len(resources),
            )

        except ValueError as exc:
            logger.warning(
                "Unable to build recommendation index: %s",
                exc,
            )

            self._reset_index()

    def recommend_courses(
        self,
        query: str,
        top_n: int = 5,
    ) -> list:
        """Recommend relevant Coursera and active Admin resources."""

        if not isinstance(query, str) or not query.strip():
            return []

        if (
            not isinstance(top_n, int)
            or isinstance(top_n, bool)
            or top_n < 1
        ):
            return []

        query = query.strip()

        try:
            # Fetch current active Admin resources.
            admin_resources = self._fetch_admin_resources()

            # Refresh index when catalog changes.
            self._refresh_index(admin_resources)

            if not SKLEARN_AVAILABLE:
                return self._keyword_recommendations(
                    query,
                    top_n,
                )

            if (
                not self.indexed_resources
                or self.word_tfidf is None
                or self.char_tfidf is None
                or self.title_tfidf is None
            ):
                return []

            # Transform query using all three vectorizers.
            word_query = self.word_tfidf.transform([query])
            char_query = self.char_tfidf.transform([query])
            title_query = self.title_tfidf.transform([query])

            # Calculate similarity scores.
            word_scores = cosine_similarity(
                word_query,
                self.word_matrix,
            ).flatten()

            char_scores = cosine_similarity(
                char_query,
                self.char_matrix,
            ).flatten()

            title_scores = cosine_similarity(
                title_query,
                self.title_matrix,
            ).flatten()

            results = []

            
            results = []

            query_tokens = self._normalize_text(query).split()

            for index, resource in enumerate(
                self.indexed_resources
            ):
                word_score = float(word_scores[index])
                char_score = float(char_scores[index])
                title_score = float(title_scores[index])

                score = (
                    WORD_WEIGHT * word_score
                    + CHAR_WEIGHT * char_score
                    + TITLE_WEIGHT * title_score
                )

                title = resource.get("course_name", "")
                searchable_text = self._normalize_text(
                    self._build_features(resource)
                )

                # Require at least one meaningful lexical match.
                lexical_match = any(
                    len(token) >= 3 and token in searchable_text
                    for token in query_tokens
                )

                # Acronym matching handles short queries such as OS.
                acronym_match = self._matches_title_acronym(
                    query,
                    title,
                )

                # Prevent character-level false positives.
                if not lexical_match and not acronym_match:
                    continue

                if acronym_match:
                    score = max(score, ACRONYM_BOOST)

                if score < SIMILARITY_THRESHOLD:
                    continue

                results.append({
                    "course_name": resource.get("course_name"),
                    "university": resource.get("university"),
                    "difficulty_level": resource.get(
                        "difficulty_level"
                    ),
                    "course_rating": resource.get(
                        "course_rating"
                    ),
                    "course_url": resource.get("course_url"),
                    "similarity_score": round(score, 4),
                    "source": resource.get("source"),
                    "resource_id": resource.get("id"),
                    "category": resource.get("category"),
                    "subject": resource.get("subject"),
                })

            results.sort(
                key=lambda item: item["similarity_score"],
                reverse=True,
            )

            return results[:top_n]


        except Exception:
            logger.exception(
                "Recommendation engine failed for query: %s",
                query,
            )
            raise

    def _keyword_recommendations(
        self,
        query: str,
        top_n: int,
    ) -> list:
        """Fallback keyword-based search without scikit-learn."""

        query_tokens = set(
            re.findall(
                r"[a-z0-9]+",
                query.lower(),
            )
        )

        if not query_tokens:
            return []

        matches = []

        resources = self.courses + self.admin_resources

        for resource in resources:
            text = self._build_features(resource).lower()
            title = resource.get("course_name", "")

            matched_tokens = [
                token for token in query_tokens
                if token in text
            ]

            acronym_match = self._matches_title_acronym(
                query,
                title,
            )

            if not matched_tokens and not acronym_match:
                continue

            title_matches = sum(
                1 for token in query_tokens
                if token in title.lower()
            )

            score = min(
                1.0,
                0.25
                + len(matched_tokens) * 0.12
                + title_matches * 0.10,
            )

            if acronym_match:
                score = max(score, ACRONYM_BOOST)

            matches.append({
                "course_name": resource.get("course_name"),
                "university": resource.get("university"),
                "difficulty_level": resource.get(
                    "difficulty_level"
                ),
                "course_rating": resource.get(
                    "course_rating"
                ),
                "course_url": resource.get("course_url"),
                "similarity_score": round(score, 4),
                "source": resource.get("source"),
                "resource_id": resource.get("id"),
                "category": resource.get("category"),
                "subject": resource.get("subject"),
            })

        matches.sort(
            key=lambda item: item["similarity_score"],
            reverse=True,
        )

        return matches[:top_n]


# Reuse one initialized service throughout this process.
recommendation_service = RecommendationService()


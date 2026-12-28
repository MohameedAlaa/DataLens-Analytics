import sklearn
print('sklearn version:', sklearn.__version__)
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder, FunctionTransformer
from sklearn.impute import SimpleImputer
from sklearn.model_selection import TimeSeriesSplit

print('All core sklearn imports succeeded!')


import aws_cdk as cdk
from stacks.mlops_stack import MLOpsStack

app = cdk.App()
MLOpsStack(app, "MLOpsStack")
app.synth()
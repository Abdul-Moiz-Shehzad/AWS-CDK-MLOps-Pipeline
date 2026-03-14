import aws_cdk as core
import aws_cdk.assertions as assertions

from mlops_cdk_pipeline.mlops_cdk_pipeline_stack import MlopsCdkPipelineStack

# example tests. To run these tests, uncomment this file along with the example
# resource in mlops_cdk_pipeline/mlops_cdk_pipeline_stack.py
def test_sqs_queue_created():
    app = core.App()
    stack = MlopsCdkPipelineStack(app, "mlops-cdk-pipeline")
    template = assertions.Template.from_stack(stack)

#     template.has_resource_properties("AWS::SQS::Queue", {
#         "VisibilityTimeout": 300
#     })

from aws_cdk import (
    Stack,
    Duration,
    RemovalPolicy,
    CfnOutput,
    Size,
    aws_s3 as s3,
    aws_s3_notifications as s3n,
    aws_lambda as lambda_,
    aws_stepfunctions as sfn,
    aws_stepfunctions_tasks as tasks,
    aws_iam as iam,
    aws_ec2 as ec2,
)
from constructs import Construct
import os


class MLOpsStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        bucket = s3.Bucket(
            self,
            "DatasetBucket",
            versioned=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        sagemaker_role = iam.Role(
            self,
            "SageMakerExecutionRole",
            assumed_by=iam.ServicePrincipal("sagemaker.amazonaws.com"),
            managed_policies=[
                iam.ManagedPolicy.from_aws_managed_policy_name("AmazonS3FullAccess"),
                iam.ManagedPolicy.from_aws_managed_policy_name("CloudWatchLogsFullAccess"),
                iam.ManagedPolicy.from_aws_managed_policy_name("AmazonSageMakerFullAccess"),
            ],
        )

        trigger_lambda = lambda_.Function(
            self,
            "TriggerLambda",
            runtime=lambda_.Runtime.PYTHON_3_9,
            handler="index.handler",
            code=lambda_.Code.from_asset(os.path.join(os.getcwd(), "lambda")),
            timeout=Duration.seconds(30),
        )

        test_lambda = lambda_.Function(
            self,
            "TestLambda",
            runtime=lambda_.Runtime.PYTHON_3_9,
            handler="test.handler",
            code=lambda_.Code.from_asset(os.path.join(os.getcwd(), "lambda")),
            timeout=Duration.minutes(1),
        )

        delete_lambda = lambda_.Function(
            self,
            "DeleteLambda",
            runtime=lambda_.Runtime.PYTHON_3_9,
            handler="delete.handler",
            code=lambda_.Code.from_asset(os.path.join(os.getcwd(), "lambda")),
            timeout=Duration.minutes(1),
        )

        bucket.grant_read(trigger_lambda)

        test_lambda.add_to_role_policy(
            iam.PolicyStatement(
                actions=["sagemaker:InvokeEndpoint"],
                resources=["*"],
            )
        )

        delete_lambda.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "sagemaker:DeleteEndpoint",
                    "sagemaker:DeleteEndpointConfig",
                    "sagemaker:DeleteModel",
                ],
                resources=["*"],
            )
        )

        training_step = tasks.SageMakerCreateTrainingJob(
            self,
            "TrainXGBoost",
            training_job_name=sfn.JsonPath.string_at("$$.Execution.Name"),
            algorithm_specification=tasks.AlgorithmSpecification(
                training_image=tasks.DockerImage.from_registry(
                    "382416733822.dkr.ecr.us-east-1.amazonaws.com/xgboost:1"
                ),
                training_input_mode=tasks.InputMode.FILE,
            ),
            input_data_config=[
                tasks.Channel(
                    channel_name="train",
                    data_source=tasks.DataSource(
                        s3_data_source=tasks.S3DataSource(
                            s3_location=tasks.S3Location.from_bucket(bucket, "train/"),
                            s3_data_type=tasks.S3DataType.S3_PREFIX,
                            s3_data_distribution_type=tasks.S3DataDistributionType.FULLY_REPLICATED,
                        )
                    ),
                )
            ],
            output_data_config=tasks.OutputDataConfig(
                s3_output_location=tasks.S3Location.from_bucket(bucket, "output/")
            ),
            resource_config=tasks.ResourceConfig(
                instance_count=1,
                instance_type=ec2.InstanceType("ml.m5.large"),
                volume_size=Size.gibibytes(30),
            ),
            stopping_condition=tasks.StoppingCondition(
                max_runtime=Duration.hours(1)
            ),
            role=sagemaker_role,
            result_path="$.Training",
        )

        create_model_step = tasks.SageMakerCreateModel(
            self,
            "CreateModel",
            model_name=sfn.JsonPath.string_at("$$.Execution.Name"),
            primary_container=tasks.ContainerDefinition(
                image=tasks.DockerImage.from_registry(
                    "382416733822.dkr.ecr.us-east-1.amazonaws.com/xgboost:1"
                ),
                mode=tasks.Mode.SINGLE_MODEL,
                model_s3_location=tasks.S3Location.from_json_expression(
                    "$.Training.ModelArtifacts.S3ModelArtifacts"
                ),
            ),
            role=sagemaker_role,
            result_path="$.Model",
        )

        create_endpoint_config_step = tasks.SageMakerCreateEndpointConfig(
            self,
            "CreateEndpointConfig",
            endpoint_config_name=sfn.JsonPath.string_at("$$.Execution.Name"),
            production_variants=[
                tasks.ProductionVariant(
                    initial_instance_count=1,
                    instance_type=ec2.InstanceType("ml.m5.large"),
                    model_name=sfn.JsonPath.string_at("$.Model.ModelName"),
                    variant_name="AllTraffic",
                )
            ],
            result_path="$.EndpointConfig",
        )

        create_endpoint_step = tasks.SageMakerCreateEndpoint(
            self,
            "CreateEndpoint",
            endpoint_name=sfn.JsonPath.string_at("$$.Execution.Name"),
            endpoint_config_name=sfn.JsonPath.string_at("$.EndpointConfig.EndpointConfigName"),
            result_path="$.Endpoint",
        )

        test_step = tasks.LambdaInvoke(
            self,
            "TestEndpoint",
            lambda_function=test_lambda,
            payload_response_only=True,
            result_path="$.TestResult",
        )

        delete_endpoint_step = tasks.LambdaInvoke(
            self,
            "DeleteEndpoint",
            lambda_function=delete_lambda,
            payload_response_only=True,
            result_path="$.Cleanup",
        )

        definition = (
            training_step
            .next(create_model_step)
            .next(create_endpoint_config_step)
            .next(create_endpoint_step)
            .next(test_step)
            .next(delete_endpoint_step)
        )

        state_machine = sfn.StateMachine(
            self,
            "MLOpsStateMachine",
            definition=definition,
            timeout=Duration.minutes(90),
        )

        state_machine.grant_start_execution(trigger_lambda)

        trigger_lambda.add_environment("STATE_MACHINE_ARN", state_machine.state_machine_arn)
        trigger_lambda.add_environment("BUCKET_NAME", bucket.bucket_name)

        bucket.add_event_notification(
            s3.EventType.OBJECT_CREATED,
            s3n.LambdaDestination(trigger_lambda),
            s3.NotificationKeyFilter(prefix="train/"),
        )

        CfnOutput(self, "BucketName", value=bucket.bucket_name)
        CfnOutput(self, "StateMachineArn", value=state_machine.state_machine_arn)